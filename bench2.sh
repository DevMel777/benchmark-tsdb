#!/usr/bin/env bash
# =====================================================================
#  EXPERIMENTO 2 — banco × gerador de carga
#  Varia quantos núcleos ficam com o BANCO e quantos ficam com o
#  GERADOR DE CARGA (TSBS), e mede o CPU dos dois a cada segundo.
#
#  Uso:  ./iniciar2.sh      (ou: nohup ./bench2.sh > execucao2.log 2>&1 &)
#  Resultado: resultados2/relatorio_experimento2.pdf
#  Se for interrompido, rode de novo: ele pula o que já terminou.
# =====================================================================
set -u
cd "$(dirname "$(readlink -f "$0")")"
export PATH=$HOME/tsbs/bin:$HOME/go/bin:/usr/local/go/bin:$PATH

# ===================== CONFIGURAÇÃO (pode editar) =====================
# Cada cenário = núcleos do banco : GB de RAM do banco : núcleos do gerador
# Padrão: banco fixo (2 núcleos / 4 GB) e gerador variando 2, 4, 6 e 8.
CENARIOS=${CENARIOS:-"2:4:2 2:4:4 2:4:6 2:4:8"}
BANCOS=${BANCOS:-"timescaledb influx questdb"}
WORKERS=${WORKERS:-"8 32"}                       # conexões simultâneas
REPS=${REPS:-2}                                  # repetições de cada teste
BATCH=5000                                       # linhas por envio
RES=resultados2
# =====================================================================

BRUTOS=$RES/brutos
mkdir -p $BRUTOS
TOTAL=$(nproc)
RAMTOTAL=$(LC_ALL=C free -g | awk '/Mem:/{print $2}')

# Processadores lógicos ordenados por núcleo FÍSICO (os 2 "irmãos" de cada
# núcleo ficam juntos). Assim banco e gerador nunca dividem o mesmo núcleo físico.
ORDEM_CPUS=($(LC_ALL=C lscpu -p=CPU,CORE 2>/dev/null | grep -v '^#' | sort -t, -k2,2n -k1,1n | cut -d, -f1))
[ ${#ORDEM_CPUS[@]} -eq $TOTAL ] || ORDEM_CPUS=($(seq 0 $((TOTAL - 1))))
FISICOS=$(LC_ALL=C lscpu -p=CORE 2>/dev/null | grep -v '^#' | sort -u | wc -l)
lista() { local IFS=,; echo "${ORDEM_CPUS[*]:$1:$2}"; }   # lista INICIO QUANTIDADE

# ---------- verificações ----------
for p in pigz jq; do command -v $p >/dev/null || sudo apt-get install -y -qq $p >/dev/null; done
python3 -c "import matplotlib; assert tuple(map(int, matplotlib.__version__.split('.')[:2])) >= (3, 4)" 2>/dev/null \
  || python3 -m pip install --user -q "matplotlib>=3.4"
for img in timescale/timescaledb:2.13.1-pg16 influxdb:1.8 questdb/questdb:latest; do
  docker image inspect $img >/dev/null 2>&1 || docker pull -q $img
done
[ -f dados/iot-timescaledb.gz ] && [ -f dados/iot-influx.gz ] || { echo "ERRO: faltam os arquivos em dados/ (rode ./instalar.sh)"; exit 1; }
LIVRE=$(df -BG --output=avail "$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /)" | tail -1 | tr -dc 0-9)
[ "${LIVRE:-0}" -lt 8 ] && { echo "ERRO: só ${LIVRE} GB livres no disco do Docker; libere pelo menos 8 GB."; exit 1; }

{
  echo "titulo=Experimento 2: banco × gerador de carga"
  echo "nucleos=$TOTAL"
  echo "fisicos=$FISICOS"
  echo "ram_gb=$RAMTOTAL"
  echo "cpu=$(LC_ALL=C lscpu | sed -n 's/^Model name: *//p' | head -1)"
  echo "ambiente=$(. /etc/os-release; echo "$PRETTY_NAME") + Docker $(docker version -f '{{.Server.Version}}' 2>/dev/null)"
  echo "cenarios=$CENARIOS"
  echo "workers=$WORKERS"
  echo "reps=$REPS"
  echo "batch=$BATCH"
} > $RES/maquina.txt

subir() {  # $1=banco $2=lista de CPUs $3=GB $4=núcleos
  local LIM="--cpuset-cpus=$2 --memory=${3}g --memory-swap=${3}g"
  local SHM=$(( $3 / 4 )); [ $SHM -lt 1 ] && SHM=1
  case $1 in
    timescaledb) docker run -d --name bench $LIM --shm-size=${SHM}g -p 15432:5432 \
                   -e POSTGRES_PASSWORD=bench -e TS_TUNE_MEMORY=${3}GB -e TS_TUNE_NUM_CPUS=$4 \
                   timescale/timescaledb:2.13.1-pg16 -c max_connections=200 >/dev/null ;;
    influx)      docker run -d --name bench $LIM -p 18086:8086 \
                   -e INFLUXDB_HTTP_MAX_BODY_SIZE=0 influxdb:1.8 >/dev/null ;;
    questdb)     docker run -d --name bench $LIM -p 19000:9000 -p 19009:9009 \
                   questdb/questdb:latest >/dev/null ;;
  esac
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

carregar() {  # $1=banco $2=workers $3=lista de CPUs do gerador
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

contar() {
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

echo "Máquina: $TOTAL processadores lógicos ($FISICOS núcleos físicos), $RAMTOTAL GB"
echo "Cenários (banco:RAM:gerador): $CENARIOS | bancos: $BANCOS | conexões: $WORKERS | repetições: $REPS"
for P in $CENARIOS; do
  IFS=: read C G L <<< "$P"
  if [ $(( C + L )) -gt $TOTAL ]; then
    echo "AVISO: cenário $P usa $((C+L)) processadores, mas a máquina tem $TOTAL. Pulando."; continue
  fi
  if [ $(( G + 3 )) -gt $RAMTOTAL ]; then
    echo "AVISO: cenário $P precisa de $((G+3)) GB de RAM na máquina (tem $RAMTOTAL). Pulando."; continue
  fi
  [ $(( C % 2 )) -eq 1 ] && echo "AVISO: $C é ímpar; banco e gerador vão dividir um núcleo físico."
  CPUS_BANCO=$(lista 0 $C)
  CPUS_GER=$(lista $C $L)
  printf "banco=%s\ngerador=%s\n" "$CPUS_BANCO" "$CPUS_GER" > $BRUTOS/c${C}g${G}l${L}_cpus.txt
  for DB in $BANCOS; do
    for W in $WORKERS; do
      for R in $(seq 1 $REPS); do
        NOME="$BRUTOS/c${C}g${G}l${L}_${DB}_w${W}_r${R}"
        if grep -q "rows in" ${NOME}_load.log 2>/dev/null; then
          echo "--- já concluído: banco $C núcl./$G GB, gerador $L núcl. | $DB | $W conexões | rep $R"; continue
        fi
        echo ">>> [$(date +%H:%M)] banco $C núcleos/$G GB (CPUs $CPUS_BANCO) | gerador $L núcleos (CPUs $CPUS_GER) | $DB | $W conexões | rep $R"
        docker rm -fv bench >/dev/null 2>&1
        subir $DB $CPUS_BANCO $G $C
        ( while true; do
            echo "$(date +%s),$(docker stats --no-stream --format '{{.CPUPerc}},{{.MemUsage}},{{.BlockIO}}' bench)"
            sleep 1
          done ) > ${NOME}_stats.csv 2>/dev/null &
        MON=$!
        python3 monitor_gerador.py ${NOME}_gerador.csv &
        MONG=$!
        carregar $DB $W $CPUS_GER > ${NOME}_load.log 2>&1
        kill $MON $MONG 2>/dev/null
        contar $DB > ${NOME}_contagem.txt 2>&1
        echo "OOMKilled=$(docker inspect -f '{{.State.OOMKilled}}' bench)" >> ${NOME}_contagem.txt
        docker logs bench > ${NOME}_banco.log 2>&1
        echo "    resultado: $(grep 'rows in' ${NOME}_load.log | sed 's/.*(mean rate /média /; s/)//') | guardadas: $(head -n1 ${NOME}_contagem.txt)"
      done
    done
  done
done
docker rm -fv bench >/dev/null 2>&1
python3 relatorio2.py && echo "PRONTO: $RES/relatorio_experimento2.pdf"
