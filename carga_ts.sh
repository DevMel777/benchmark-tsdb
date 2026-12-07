#!/usr/bin/env bash
# Uso: ./carga_ts.sh CPUS GB "opções extras do PostgreSQL"
cd "$(dirname "$(readlink -f "$0")")"
CPUS=$1; GB=$2; EXTRA=$3; N=$(echo $CPUS | tr ',' '\n' | wc -l)
docker rm -fv bench >/dev/null 2>&1
docker run -d --name bench --cpuset-cpus=$CPUS --memory=${GB}g --memory-swap=${GB}g --shm-size=1g -p 15432:5432 \
  -e POSTGRES_PASSWORD=bench -e TS_TUNE_MEMORY=${GB}GB -e TS_TUNE_NUM_CPUS=$N \
  timescale/timescaledb:2.13.1-pg16 -c max_connections=200 $EXTRA >/dev/null
until docker exec bench pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done; sleep 5
echo -n "banco $CPUS | $GB GB | $EXTRA: "
taskset -c 4,10,5,11 pigz -dc dados/iot-timescaledb-1000x3d.gz | taskset -c 4,10,5,11 ~/tsbs/bin/tsbs_load_timescaledb \
  --host=localhost --port=15432 --user=postgres --pass=bench --db-name=benchmark \
  --workers=8 --batch-size=5000 --hash-workers=false 2>&1 | sed -n 's/.*(mean rate \(.*\))/\1/p'
docker rm -fv bench >/dev/null
