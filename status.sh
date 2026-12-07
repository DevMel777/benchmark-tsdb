#!/usr/bin/env bash
# Mostra o andamento do benchmark.
cd "$(dirname "$(readlink -f "$0")")"
FEITAS=$(grep -l "rows in" resultados/brutos/*_load.log 2>/dev/null | wc -l)
echo "Rodadas concluídas: $FEITAS de 48"
if pgrep -f "bench.sh" >/dev/null; then echo "Situação: RODANDO"; else echo "Situação: parado"; fi
echo "--- últimas linhas do log ---"
tail -n 6 execucao.log 2>/dev/null
[ -f resultados/relatorio_final.pdf ] && echo && echo "Relatório: $(pwd)/resultados/relatorio_final.pdf"
