#!/usr/bin/env bash
# Mostra o andamento do EXPERIMENTO 2.
cd "$(dirname "$(readlink -f "$0")")"
. <(grep -E '^(CENARIOS|BANCOS|WORKERS|REPS)=' bench2.sh)
TOT=$(( $(echo $CENARIOS | wc -w) * $(echo $BANCOS | wc -w) * $(echo $WORKERS | wc -w) * REPS ))
FEITAS=$(grep -l "rows in" resultados2/brutos/*_load.log 2>/dev/null | wc -l)
echo "Rodadas concluídas: $FEITAS de $TOT"
if pgrep -f "bench2.sh" >/dev/null; then echo "Situação: RODANDO"; else echo "Situação: parado"; fi
echo "--- últimas linhas do log ---"
tail -n 6 execucao2.log 2>/dev/null
[ -f resultados2/relatorio_experimento2.pdf ] && echo && echo "Relatório: $(pwd)/resultados2/relatorio_experimento2.pdf"
