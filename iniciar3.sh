#!/usr/bin/env bash
# Inicia o EXPERIMENTO 3 em segundo plano (pode fechar o terminal depois).
# Se for interrompido, rode de novo: ele continua de onde parou.
cd "$(dirname "$(readlink -f "$0")")"
if pgrep -f "bench[23]*.sh" >/dev/null; then
  echo "Já existe um benchmark rodando. Espere terminar."; exit 0
fi
[ -x "$HOME/tsbs/bin/tsbs_load_questdb" ] || { echo "Rode ./instalar.sh antes."; exit 1; }
chmod +x bench3.sh
if systemd-inhibit --what=sleep:idle --who=benchmark --why=teste true 2>/dev/null; then
  nohup systemd-inhibit --what=sleep:idle --who=benchmark --why="Benchmark em andamento" ./bench3.sh >> execucao3.log 2>&1 &
  echo "Suspensão automática bloqueada enquanto o teste roda."
else
  nohup ./bench3.sh >> execucao3.log 2>&1 &
  echo "AVISO: desative a suspensão em Configurações > Gerenciamento de energia."
fi
echo "Experimento 3 iniciado. Na primeira vez ele gera os dados de 3 dias (~30-40 min) antes dos testes."
sleep 30; tail -n 4 execucao3.log
