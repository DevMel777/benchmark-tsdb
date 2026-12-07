#!/usr/bin/env bash
# Uso: ./espera_ts.sh CPUS_DO_BANCO GB    ex.: ./espera_ts.sh 0,6 4
cd "$(dirname "$(readlink -f "$0")")"
CPUS=${1:-0,6}; GB=${2:-4}; N=$(echo $CPUS | tr ',' '\n' | wc -l)
F=dados/iot-timescaledb-1000x3d.gz; [ -f $F ] || F=dados/iot-timescaledb.gz
docker rm -fv bench >/dev/null 2>&1
docker run -d --name bench --cpuset-cpus=$CPUS --memory=${GB}g --memory-swap=${GB}g --shm-size=1g -p 15432:5432 \
  -e POSTGRES_PASSWORD=bench -e TS_TUNE_MEMORY=${GB}GB -e TS_TUNE_NUM_CPUS=$N \
  timescale/timescaledb:2.13.1-pg16 -c max_connections=200 >/dev/null
until docker exec bench pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done; sleep 5
taskset -c 4,10,5,11 pigz -dc $F | taskset -c 4,10,5,11 ~/tsbs/bin/tsbs_load_timescaledb \
  --host=localhost --port=15432 --user=postgres --pass=bench --db-name=benchmark \
  --workers=8 --batch-size=5000 --hash-workers=false > /tmp/carga_ts.log 2>&1 &
sleep 20
echo "Amostrando 120 s (banco nos CPUs $CPUS, $GB GB)..."
for i in $(seq 120); do
  docker exec bench psql -U postgres -d benchmark -tAc \
  "SELECT coalesce(wait_event_type,'CPU')||':'||coalesce(wait_event,'executando')
   FROM pg_stat_activity WHERE datname='benchmark' AND state='active' AND pid<>pg_backend_pid();" 2>/dev/null
  sleep 1
done | sort | uniq -c | sort -rn | head -15
pkill -f tsbs_load_timescaledb; docker rm -fv bench >/dev/null; echo "concluído"
