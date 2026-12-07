#!/usr/bin/env bash
# =====================================================================
#  Benchmark de ingestão (TimescaleDB, InfluxDB, QuestDB) variando o
#  tamanho da "máquina" do banco: núcleos e RAM.
#
#  Uso (roda em segundo plano, mesmo fechando o terminal):
#     nohup ./bench.sh > execucao.log 2>&1 &
#
#  No fim gera UM arquivo: resultados/relatorio_final.pdf
#  Se for interrompido, rode de novo: ele pula o que já terminou.
# =====================================================================
set -u
cd "$(dirname "$(readlink -f "$0")")"
export PATH=$HOME/tsbs/bin:$HOME/go/bin:/usr/local/go/bin:$PATH

# ===================== CONFIGURAÇÃO (pode editar) =====================
PERFIS=${PERFIS:-"2:4 4:6 6:8 8:10"}           # núcleos:GB de RAM do banco
BANCOS=${BANCOS:-"timescaledb influx questdb"}
WORKERS=${WORKERS:-"8 32"}                      # conexões simultâneas
REPS=${REPS:-2}                                 # repetições de cada teste
BATCH=5000                                      # linhas por envio
# =====================================================================

BRUTOS=resultados/brutos
mkdir -p $BRUTOS
TOTAL=$(nproc)
RAMTOTAL=$(LC_ALL=C free -g | awk '/Mem:/{print $2}')

# ---------- dependências (instala só o que faltar) ----------
for p in pigz jq; do command -v $p >/dev/null || sudo apt-get install -y -qq $p >/dev/null; done
python3 -c "import matplotlib; assert tuple(map(int, matplotlib.__version__.split('.')[:2])) >= (3, 4)" 2>/dev/null \
  || python3 -m pip install --user -q "matplotlib>=3.4"
for img in timescale/timescaledb:2.13.1-pg16 influxdb:1.8 questdb/questdb:latest; do
  docker image inspect $img >/dev/null 2>&1 || docker pull -q $img
done
[ -f dados/iot-timescaledb.gz ] && [ -f dados/iot-influx.gz ] || { echo "ERRO: faltam os arquivos em dados/"; exit 1; }
LIVRE=$(df -BG --output=avail "$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /)" | tail -1 | tr -dc 0-9)
[ "${LIVRE:-0}" -lt 8 ] && { echo "ERRO: só ${LIVRE} GB livres no disco do Docker; libere pelo menos 8 GB."; exit 1; }

# ---------- registra a máquina hospedeira e a configuração ----------
{
  echo "nucleos=$TOTAL"
  echo "ram_gb=$(LC_ALL=C free -g | awk '/Mem:/{print $2}')"
  echo "cpu=$(LC_ALL=C lscpu | sed -n 's/^Model name: *//p' | head -1)"
  echo "ambiente=$(. /etc/os-release; echo "$PRETTY_NAME") + Docker $(docker version -f '{{.Server.Version}}' 2>/dev/null)"
  echo "perfis=$PERFIS"
  echo "workers=$WORKERS"
  echo "reps=$REPS"
  echo "batch=$BATCH"
} > resultados/maquina.txt

subir() {  # $1=banco $2=núcleos $3=GB
  local LIM="--cpuset-cpus=0-$(( $2 - 1 )) --memory=${3}g --memory-swap=${3}g"
  local SHM=$(( $3 / 4 )); [ $SHM -lt 1 ] && SHM=1
  case $1 in
    timescaledb) docker run -d --name bench $LIM --shm-size=${SHM}g -p 15432:5432 \
                   -e POSTGRES_PASSWORD=bench -e TS_TUNE_MEMORY=${3}GB -e TS_TUNE_NUM_CPUS=$2 \
                   timescale/timescaledb:2.13.1-pg16 -c max_connections=200 >/dev/null ;;
    influx)      docker run -d --name bench $LIM -p 18086:8086 \
                   -e INFLUXDB_HTTP_MAX_BODY_SIZE=0 influxdb:1.8 >/dev/null ;;
    questdb)     docker run -d --name bench $LIM -p 19000:9000 -p 19009:9009 \
                   questdb/questdb:latest >/dev/null ;;
  esac
  # espera o banco ficar pronto (até 90 s)
  for i in $(seq 1 90); do
    case $1 in
      timescaledb) docker exec bench pg_isready -h localhost -U postgres >/dev/null 2>&1 && break ;;
      influx)      curl -sf localhost:18086/ping >/dev/null && break ;;
      questdb)     curl -sf localhost:19000 >/dev/null && break ;;
    esac
    sleep 1
  done
  sleep 5
}

carregar() {  # $1=banco $2=workers $3=núcleos do gerador de carga
  case $1 in
    timescaledb) taskset -c $3 pigz -dc dados/iot-timescaledb.gz | taskset -c $3 tsbs_load_timescaledb \
                   --host=localhost --port=15432 --user=postgres --pass=bench --db-name=benchmark \
                   --workers=$2 --batch-size=$BATCH --hash-workers=false --reporting-period=1s ;;
    influx)      taskset -c $3 pigz -dc dados/iot-influx.gz | taskset -c $3 tsbs_load_influx \
                   --urls=http://localhost:18086 --db-name=benchmark \
                   --workers=$2 --batch-size=$BATCH --reporting-period=1s ;;
    questdb)     taskset -c $3 pigz -dc dados/iot-influx.gz | taskset -c $3 tsbs_load_questdb \
                   --ilp-bind-to=127.0.0.1:19009 --url=http://localhost:19000/ \
                   --workers=$2 --batch-size=$BATCH --reporting-period=1s ;;
  esac
}

contar() {  # quantas linhas ficaram guardadas no banco
  case $1 in
    timescaledb) docker exec bench psql -U postgres -d benchmark -tAc \
                   "SELECT (SELECT count(*) FROM readings)+(SELECT count(*) FROM diagnostics);" ;;
    influx)      curl -s 'http://localhost:18086/query?db=benchmark' \
                   --data-urlencode "q=SELECT count(*) FROM readings; SELECT count(*) FROM \"diagnostics\"" \
                   | jq "[.results[].series[0].values[0][1:] | max] | add" ;;
    questdb)     sleep 30
                 R=$(curl -sG localhost:19000/exec --data-urlencode "query=SELECT count() FROM readings")
                 D=$(curl -sG localhost:19000/exec --data-urlencode "query=SELECT count() FROM diagnostics")
                 echo $(( $(echo "$R" | jq '.dataset[0][0] // 0') + $(echo "$D" | jq '.dataset[0][0] // 0') )) ;;
  esac
}

echo "Máquina: $TOTAL núcleos | perfis: $PERFIS | bancos: $BANCOS | conexões: $WORKERS | repetições: $REPS"
for P in $PERFIS; do
  C=${P%%:*}; G=${P##*:}
  if [ $(( G + 3 )) -gt $RAMTOTAL ]; then
    echo "AVISO: o perfil de $G GB precisa de pelo menos $((G+3)) GB de RAM na máquina (esta tem $RAMTOTAL). Pulando."
    continue
  fi
  if [ $(( C + 2 )) -gt $TOTAL ]; then
    echo "AVISO: o perfil de $C núcleos precisa de uma máquina com pelo menos $((C+2)) núcleos (esta tem $TOTAL). Pulando."
    continue
  fi
  LC="$C-$(( TOTAL - 1 ))"   # o banco usa os núcleos 0..C-1; o gerador de carga usa o resto
  for DB in $BANCOS; do
    for W in $WORKERS; do
      for R in $(seq 1 $REPS); do
        NOME="$BRUTOS/c${C}g${G}_${DB}_w${W}_r${R}"
        if grep -q "rows in" ${NOME}_load.log 2>/dev/null; then
          echo "--- já concluído: $C núcleos/$G GB | $DB | $W conexões | rep $R"; continue
        fi
        echo ">>> [$(date +%H:%M)] $C núcleos / $G GB | $DB | $W conexões | repetição $R"
        docker rm -fv bench >/dev/null 2>&1
        subir $DB $C $G
        ( while true; do
            echo "$(date +%s),$(docker stats --no-stream --format '{{.CPUPerc}},{{.MemUsage}},{{.BlockIO}}' bench)"
            sleep 1
          done ) > ${NOME}_stats.csv 2>/dev/null &
        MON=$!
        carregar $DB $W $LC > ${NOME}_load.log 2>&1
        kill $MON 2>/dev/null
        contar $DB > ${NOME}_contagem.txt 2>&1
        echo "OOMKilled=$(docker inspect -f '{{.State.OOMKilled}}' bench)" >> ${NOME}_contagem.txt
        docker logs bench > ${NOME}_banco.log 2>&1
        echo "    resultado: $(grep 'rows in' ${NOME}_load.log | sed 's/.*(mean rate /média /; s/)//') | guardadas: $(head -n1 ${NOME}_contagem.txt)"
      done
    done
  done
done
docker rm -fv bench >/dev/null 2>&1
python3 relatorio_final.py && echo "PRONTO: resultados/relatorio_final.pdf"
