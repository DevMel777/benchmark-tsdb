# Benchmark de ingestão: TimescaleDB, InfluxDB e QuestDB

Comparação de desempenho de ingestão usando o TSBS (cenário `iot`,
1000 dispositivos x 3 dias), variando CPUs, memória e workers.

## Estrutura

| Experimento | Scripts | Resultados | Relatório |
|---|---|---|---|
| 1: escala de recursos | `bench.sh`, `iniciar.sh`, `status.sh` | `resultados/` | `resultados/relatorio_final.pdf` |
| 2: núcleos do gerador | `bench2.sh`, `iniciar2.sh`, `status2.sh` | `resultados2/` | `resultados2/relatorio_experimento2.pdf` |
| 3: repetições, TimescaleDB async | `bench3.sh`, `iniciar3.sh`, `status3.sh` | `resultados3/` | `resultados3/relatorio_experimento3.pdf` |

Notas detalhadas de cada experimento: `LEIA-ME.txt`,
`LEIA-ME-EXPERIMENTO2.txt`, `LEIA-ME-EXPERIMENTO3.txt`.

Nomenclatura dos arquivos brutos:
`c<CPUs>g<GB>[l<núcleos do gerador>]_<banco>_w<workers>_r<repetição>_*`.

## Como rodar

1. Instalar dependências, TSBS e bancos:
   ```bash
   ./instalar.sh
   ```
2. Gerar os dados (não versionados, ficam em `dados/`). Siga o
   `LEIA-ME.txt` para os parâmetros usados.
3. Iniciar um experimento (roda em segundo plano):
   ```bash
   ./iniciar.sh     # experimento 1
   ./iniciar2.sh    # experimento 2
   ./iniciar3.sh    # experimento 3
   ```
4. Acompanhar:
   ```bash
   ./status.sh      # ou status2.sh / status3.sh
   ```
5. Gerar o relatório:
   ```bash
   python3 relatorio_final.py   # exp1
   python3 relatorio2.py        # exp2
   python3 relatorio3.py        # exp3
   ```

## Observação

O TimescaleDB perdeu desempenho com mais carga por rodar sobre o
PostgreSQL (MVCC, WAL e autovacuum competindo com a ingestão).
Os logs de banco (`*_banco.log`) e os dados gerados não estão no
repositório por causa do tamanho.
