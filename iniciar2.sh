#!/usr/bin/env bash
# Inicia o EXPERIMENTO 2 em segundo plano (pode fechar o terminal depois).
# Se for interrompido, rode de novo: ele continua de onde parou.
cd "$(dirname "$(readlink -f "$0")")"
if pgrep -f "bench2.sh" >/dev/null || pgrep -f "bench.sh" >/dev/null; then
  echo "Já existe um benchmark rodando. Espere terminar (./status2.sh)."; exit 0
fi
[ -x "$HOME/tsbs/bin/tsbs_load_questdb" ] && [ -s dados/iot-influx.gz ] || { echo "Rode ./instalar.sh antes."; exit 1; }
chmod +x bench2.sh
if systemd-inhibit --what=sleep:idle --who=benchmark --why=teste true 2>/dev/null; then
  nohup systemd-inhibit --what=sleep:idle --who=benchmark --why="Benchmark em andamento" ./bench2.sh >> execucao2.log 2>&1 &
  echo "Suspensão automática bloqueada enquanto o teste roda."
else
  nohup ./bench2.sh >> execucao2.log 2>&1 &
  echo "AVISO: desative a suspensão em Configurações > Gerenciamento de energia."
fi
echo "Experimento 2 iniciado. Aguarde..."
sleep 60; tail -n 5 execucao2.log
