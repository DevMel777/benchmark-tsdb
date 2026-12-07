#!/usr/bin/env bash
# Inicia o benchmark em segundo plano (pode fechar o terminal depois).
# Se for interrompido, rode de novo: ele continua de onde parou.
cd "$(dirname "$(readlink -f "$0")")"
if pgrep -f "bench.sh" >/dev/null; then
  echo "O benchmark já está rodando. Use ./status.sh para acompanhar."; exit 0
fi
[ -x "$HOME/tsbs/bin/tsbs_load_questdb" ] && [ -s dados/iot-influx.gz ] || { echo "Rode ./instalar.sh antes."; exit 1; }
# impede o PC de suspender enquanto o teste roda (se o sistema permitir)
if systemd-inhibit --what=sleep:idle --who=benchmark --why=teste true 2>/dev/null; then
  nohup systemd-inhibit --what=sleep:idle --who=benchmark --why="Benchmark em andamento" ./bench.sh >> execucao.log 2>&1 &
  echo "Suspensão automática bloqueada enquanto o teste roda."
else
  nohup ./bench.sh >> execucao.log 2>&1 &
  echo "AVISO: desative a suspensão em Configurações > Gerenciamento de energia."
fi
echo "Benchmark iniciado. Aguarde 1-2 minutos e rode ./status.sh"
sleep 60; tail -n 4 execucao.log
