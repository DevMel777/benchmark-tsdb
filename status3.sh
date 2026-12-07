#!/usr/bin/env bash
# Mostra o andamento do EXPERIMENTO 3.
cd "$(dirname "$(readlink -f "$0")")"
. <(grep -E '^(CENARIOS|BANCOS|REPS|DIAG_TS|DIAG_REPS)=' bench3.sh)
NC=$(echo $CENARIOS | wc -w); NB=$(echo $BANCOS | wc -w)
TOT=$(( NC * NB * REPS )); [ "$DIAG_TS" = 1 ] && TOT=$(( TOT + NC * DIAG_REPS ))
FEITAS=$(ls resultados3/brutos/*_load.log 2>/dev/null | wc -l)
echo "Rodadas concluídas: $FEITAS de $TOT"
if pgrep -f "bench3.sh" >/dev/null; then echo "Situação: RODANDO"; else echo "Situação: parado"; fi
echo "--- últimas linhas do log ---"
tail -n 6 execucao3.log 2>/dev/null
[ -f resultados3/relatorio_experimento3.pdf ] && echo && echo "Relatório: $(pwd)/resultados3/relatorio_experimento3.pdf"
