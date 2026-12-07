#!/usr/bin/env bash
# =====================================================================
#  EXPERIMENTO 3 — escalabilidade por núcleo FÍSICO, com gerador fixo
#
#  Correções em relação aos experimentos 1 e 2:
#   - banco e gerador separados por núcleo físico (nunca dividem núcleo)
#   - gerador de carga FIXO em todos os cenários
#   - teto do gerador medido sem banco (--do-load=false)
#   - 5 repetições, intervalo de confiança de 95%
#   - período simulado maior (3 dias)
#   - média "em regime" (descarta os 5 s iniciais)
#   - QuestDB: espera até todas as linhas ficarem visíveis antes de contar
#   - InfluxDB: perda calculada contra o valor esperado (pontos duplicados
#     e contagem por campo considerados)
#   - diagnóstico do disco: TimescaleDB também com synchronous_commit=off
#
#  Uso:  ./iniciar3.sh       Resultado: resultados3/relatorio_experimento3.pdf
#  Se for interrompido, rode de novo: ele pula o que já terminou.
# =====================================================================
set -u
cd "$(dirname "$(readlink -f "$0")")"
export PATH=$HOME/tsbs/bin:$HOME/go/bin:/usr/local/go/bin:$PATH

# ===================== CONFIGURAÇÃO (pode editar) =====================
# Cenário = threads do banco : GB de RAM do banco : threads do gerador
# (2 threads = 1 núcleo físico no Ryzen 5 5600G)
CENARIOS=${CENARIOS:-"2:4:4 4:6:4 6:8:4 8:10:4"}
BANCOS=${BANCOS:-"timescaledb influx questdb"}
REPS=${REPS:-5}                  # repetições de cada teste
WORKERS=${WORKERS:-8}            # conexões simultâneas (32 nunca foi melhor)
DIAG_TS=${DIAG_TS:-1}            # 1 = roda também o TimescaleDB sem esperar o disco
DIAG_REPS=${DIAG_REPS:-3}        # repetições desse diagnóstico
DISPOSITIVOS=${DISPOSITIVOS:-1000}
DIAS=${DIAS:-3}                  # período simulado
BATCH=5000
RES=${RES:-resultados3}
# =====================================================================

BRUTOS=$RES/brutos
mkdir -p $BRUTOS dados
TOTAL=$(nproc)
RAMTOTAL=$(LC_ALL=C free -g | awk '/Mem:/{print $2}')
ORDEM_CPUS=($(LC_ALL=C lscpu -p=CPU,CORE 2>/dev/null | grep -v '^#' | sort -t, -k2,2n -k1,1n | cut -d, -f1))
[ ${#ORDEM_CPUS[@]} -eq $TOTAL ] || ORDEM_CPUS=($(seq 0 $((TOTAL - 1))))
FISICOS=$(LC_ALL=C lscpu -p=CORE 2>/dev/null | grep -v '^#' | sort -u | wc -l)
IRMAOS=$(LC_ALL=C lscpu -p=CPU,CORE | grep -v '^#' | sort -t, -k2,2n -k1,1n | awk -F, '{a[$2]=a[$2] (a[$2]==""?"":"+") $1} END{for(k in a) printf "%s ", a[k]}' | tr ' ' '\n' | sort -t+ -k1,1n | paste -sd' ')
lista() { local IFS=,; echo "${ORDEM_CPUS[*]:$1:$2}"; }

# ---------- verificações ----------
for p in pigz jq; do command -v $p >/dev/null || sudo apt-get install -y -qq $p >/dev/null; done
python3 -c "import matplotlib; assert tuple(map(int, matplotlib.__version__.split('.')[:2])) >= (3, 4)" 2>/dev/null \
  || python3 -m pip install --user -q "matplotlib>=3.4"
for img in timescale/timescaledb:2.13.1-pg16 influxdb:1.8 questdb/questdb:latest; do
  docker image inspect $img >/dev/null 2>&1 || docker pull -q $img
done
LIVRE=$(df -BG --output=avail "$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /)" | tail -1 | tr -dc 0-9)
[ "${LIVRE:-0}" -lt 30 ] && { echo "ERRO: só ${LIVRE} GB livres no disco do Docker; são necessários 30 GB."; exit 1; }

# ---------- dados (gerados uma vez) ----------
SUF="${DISPOSITIVOS}x${DIAS}d"
FTS=dados/iot-timescaledb-$SUF.gz
FIN=dados/iot-influx-$SUF.gz
REF=dados/referencia-$SUF.txt
FIM_DADOS=$(date -u -d "2026-01-01 +$DIAS days" +%Y-%m-%dT00:00:00Z)
GERA="--use-case=iot --seed=123 --scale=$DISPOSITIVOS --timestamp-start=2026-01-01T00:00:00Z --timestamp-end=$FIM_DADOS --log-interval=10s"
for par in "timescaledb:$FTS" "influx:$FIN"; do
  fmt=${par%%:*}; arq=${par#*:}
  if [ ! -s "$arq" ] || ! pigz -t "$arq" 2>/dev/null; then
    echo "Gerando $arq ($DISPOSITIVOS dispositivos, $DIAS dias)..."
    tsbs_generate_data $GERA --format=$fmt | pigz > "$arq.tmp" && mv "$arq.tmp" "$arq"
  fi
done
if [ ! -s "$REF" ]; then
  echo "Calculando valores de referência dos dados (alguns minutos)..."
  pigz -dc $FIN | awk 'NF<3 {next} {split($1,a,","); m=a[1]; n=split($2,f,","); for(i=1;i<=n;i++){split(f[i],kv,"="); c[m SUBSEP kv[1]]++}; tot++}
    END{for(k in c){split(k,p,SUBSEP); if(c[k]>mx[p[1]]) mx[p[1]]=c[k]} for(m in mx) s+=mx[m]; print "linhas=" tot; print "visiveis_influx=" s}' > $REF
  DUP=$(pigz -dc $FIN | awk '{print $1, $NF}' | LC_ALL=C sort -S 2G | uniq -c | awk '$1>1 {s+=$1-1} END {print s+0}')
  VIS=$(sed -n 's/^visiveis_influx=//p' $REF)
  echo "duplicados=$DUP" >> $REF
  echo "esperado_influx=$(( VIS - DUP ))" >> $REF
fi

# ---------- registro da máquina ----------
{
  echo "titulo=Experimento 3: escalabilidade por núcleo físico, gerador fixo"
  echo "nucleos=$TOTAL"
  echo "fisicos=$FISICOS"
  echo "irmaos=$IRMAOS"
  echo "ram_gb=$RAMTOTAL"
  echo "cpu=$(LC_ALL=C lscpu | sed -n 's/^Model name: *//p' | head -1)"
  echo "disco=$(lsblk -dno MODEL,SIZE,ROTA "$(df --output=source / | tail -1 | sed 's/[0-9]*$//')" 2>/dev/null | awk '{r=$NF; $NF=""; print $0 (r==0?"(SSD)":"(HD)")}')"
  echo "ambiente=$(. /etc/os-release; echo "$PRETTY_NAME") + Docker $(docker version -f '{{.Server.Version}}' 2>/dev/null)"
  echo "cenarios=$CENARIOS"
  echo "workers=$WORKERS"
  echo "reps=$REPS"
  echo "diag_reps=$DIAG_REPS"
  echo "batch=$BATCH"
  echo "dispositivos=$DISPOSITIVOS"
  echo "dias=$DIAS"
  cat $REF
} > $RES/maquina.txt

# ---------- teto do gerador (sem banco) ----------
for L in $(for P in $CENARIOS; do echo ${P##*:}; done | sort -un); do
  CPUS_GER=$(lista $(( TOTAL - L )) $L)
  for par in "timescaledb:$FTS" "influx:$FIN"; do
    fmt=${par%%:*}; arq=${par#*:}
    grep -q "^$L,$fmt," $RES/teto_gerador.txt 2>/dev/null && continue
    X=""; [ $fmt = timescaledb ] && X="--hash-workers=false"
    echo "Medindo o teto do gerador ($fmt, $L threads, sem banco)..."
    V=$(taskset -c $CPUS_GER pigz -dc $arq | taskset -c $CPUS_GER tsbs_load_$fmt --do-load=false \
          --workers=$WORKERS --batch-size=$BATCH $X 2>&1 | sed -n 's/.*rows in.*mean rate \([0-9.]*\).*/\1/p')
    [ -n "$V" ] && echo "$L,$fmt,$V" >> $RES/teto_gerador.txt
  done
done

subir() {  # $1=banco $2=CPUs $3=GB $4=threads
  local LIM="--cpuset-cpus=$2 --memory=${3}g --memory-swap=${3}g"
  local SHM=$(( $3 / 4 )); [ $SHM -lt 1 ] && SHM=1
  local EXTRA=""; [ $1 = timescaledb_async ] && EXTRA="-c synchronous_commit=off"
  case $1 in
    timescaledb*) docker run -d --name bench $LIM --shm-size=${SHM}g -p 15432:5432 \
                    -e POSTGRES_PASSWORD=bench -e TS_TUNE_MEMORY=${3}GB -e TS_TUNE_NUM_CPUS=$4 \
                    timescale/timescaledb:2.13.1-pg16 -c max_connections=200 $EXTRA >/dev/null ;;
    influx)       docker run -d --name bench $LIM -p 18086:8086 \
                    -e INFLUXDB_HTTP_MAX_BODY_SIZE=0 influxdb:1.8 >/dev/null ;;
    questdb)      docker run -d --name bench $LIM -p 19000:9000 -p 19009:9009 \
                    questdb/questdb:latest >/dev/null ;;
  esac
  for i in $(seq 1 90); do
    case $1 in
      timescaledb*) docker exec bench pg_isready -h localhost -U postgres >/dev/null 2>&1 && break ;;
      influx)       curl -sf localhost:18086/ping >/dev/null && break ;;
      questdb)      curl -sf localhost:19000 >/dev/null && break ;;
    esac
    sleep 1
  done
  sleep 5
}

carregar() {  # $1=banco $2=CPUs do gerador
  case $1 in
    timescaledb*) taskset -c $2 pigz -dc $FTS | taskset -c $2 tsbs_load_timescaledb \
                    --host=localhost --port=15432 --user=postgres --pass=bench --db-name=benchmark \
                    --workers=$WORKERS --batch-size=$BATCH --hash-workers=false --reporting-period=1s ;;
    influx)       taskset -c $2 pigz -dc $FIN | taskset -c $2 tsbs_load_influx \
                    --urls=http://localhost:18086 --db-name=benchmark \
                    --workers=$WORKERS --batch-size=$BATCH --reporting-period=1s ;;
    questdb)      taskset -c $2 pigz -dc $FIN | taskset -c $2 tsbs_load_questdb \
                    --ilp-bind-to=127.0.0.1:19009 --url=http://localhost:19000/ \
                    --workers=$WORKERS --batch-size=$BATCH --reporting-period=1s ;;
  esac
}

contar() {  # $1=banco $2=linhas enviadas
  local T0=$(date +%s)
  case $1 in
    timescaledb*) docker exec bench psql -U postgres -d benchmark -tAc \
                    "SELECT (SELECT count(*) FROM readings)+(SELECT count(*) FROM diagnostics);" ;;
    influx)       curl -s 'http://localhost:18086/query?db=benchmark' \
                    --data-urlencode "q=SELECT count(*) FROM readings; SELECT count(*) FROM \"diagnostics\"" \
                    | jq "[.results[].series[0].values[0][1:] | max] | add" ;;
    questdb)      # o QuestDB grava em segundo plano: espera até todas as linhas ficarem visíveis
                  local N=0 ANT=-1 IGUAIS=0
                  for i in $(seq 1 120); do
                    R=$(curl -sG localhost:19000/exec --data-urlencode "query=SELECT count() FROM readings")
                    D=$(curl -sG localhost:19000/exec --data-urlencode "query=SELECT count() FROM diagnostics")
                    N=$(( $(echo "$R" | jq '.dataset[0][0] // 0' 2>/dev/null || echo 0) + $(echo "$D" | jq '.dataset[0][0] // 0' 2>/dev/null || echo 0) ))
                    [ "$N" -ge "$2" ] && break
                    if [ "$N" -eq "$ANT" ]; then IGUAIS=$((IGUAIS + 1)); [ $IGUAIS -ge 6 ] && break; else IGUAIS=0; fi
                    ANT=$N; sleep 5
                  done
                  echo $N ;;
  esac
  echo "espera_s=$(( $(date +%s) - T0 ))"
}

# ---------- lista de testes ----------
TESTES=""
for DB in $BANCOS; do TESTES="$TESTES $DB:$REPS"; done
[ "$DIAG_TS" = 1 ] && TESTES="$TESTES timescaledb_async:$DIAG_REPS"

echo "Máquina: $TOTAL threads ($FISICOS núcleos físicos; irmãos: $IRMAOS), $RAMTOTAL GB"
echo "Dados: $DISPOSITIVOS dispositivos, $DIAS dias ($(sed -n 's/^linhas=//p' $REF) linhas)"
echo "Cenários (banco:RAM:gerador): $CENARIOS | testes: $TESTES | conexões: $WORKERS"
for P in $CENARIOS; do
  IFS=: read C G L <<< "$P"
  if [ $(( C + L )) -gt $TOTAL ]; then echo "AVISO: cenário $P usa $((C+L)) threads (máquina: $TOTAL). Pulando."; continue; fi
  if [ $(( G + 3 )) -gt $RAMTOTAL ]; then echo "AVISO: cenário $P precisa de $((G+3)) GB (máquina: $RAMTOTAL). Pulando."; continue; fi
  CPUS_BANCO=$(lista 0 $C)
  CPUS_GER=$(lista $(( TOTAL - L )) $L)      # gerador sempre nos MESMOS núcleos (os últimos)
  printf "banco=%s\ngerador=%s\n" "$CPUS_BANCO" "$CPUS_GER" > $BRUTOS/c${C}g${G}l${L}_cpus.txt
  for T in $TESTES; do
    DB=${T%%:*}; NR=${T##*:}
    for R in $(seq 1 $NR); do
      NOME="$BRUTOS/c${C}g${G}l${L}_${DB}_w${WORKERS}_r${R}"
      if grep -q "rows in" ${NOME}_load.log 2>/dev/null; then
        echo "--- já concluído: $P | $DB | rep $R"; continue
      fi
      echo ">>> [$(date +%H:%M)] banco $C threads/$G GB (CPUs $CPUS_BANCO) | gerador $L threads (CPUs $CPUS_GER) | $DB | rep $R/$NR"
      docker rm -fv bench >/dev/null 2>&1
      sync; sleep 3
      subir $DB $CPUS_BANCO $G $C
      ( while true; do
          echo "$(date +%s),$(docker stats --no-stream --format '{{.CPUPerc}},{{.MemUsage}},{{.BlockIO}}' bench)"
          sleep 1
        done ) > ${NOME}_stats.csv 2>/dev/null &
      MON=$!
      python3 monitor_gerador.py ${NOME}_gerador.csv &
      MONG=$!
      carregar $DB $CPUS_GER > ${NOME}_load.log.tmp 2>&1
      kill $MON $MONG 2>/dev/null
      ENV=$(sed -n 's/.*loaded \([0-9]*\) rows in.*/\1/p' ${NOME}_load.log.tmp)
      contar $DB ${ENV:-0} > ${NOME}_contagem.txt 2>&1
      echo "OOMKilled=$(docker inspect -f '{{.State.OOMKilled}}' bench)" >> ${NOME}_contagem.txt
      docker logs bench > ${NOME}_banco.log 2>&1
      mv ${NOME}_load.log.tmp ${NOME}_load.log
      echo "    resultado: $(grep 'rows in' ${NOME}_load.log | sed 's/.*(mean rate /média /; s/)//') | guardadas: $(head -n1 ${NOME}_contagem.txt)"
    done
  done
done
docker rm -fv bench >/dev/null 2>&1
python3 relatorio3.py && echo "PRONTO: $RES/relatorio_experimento3.pdf"
