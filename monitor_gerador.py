#!/usr/bin/env python3
"""Mede, a cada segundo, quanto de CPU o gerador de carga está usando.
Soma os processos tsbs_load_* (envio) e pigz (descompactação dos dados).
Saída CSV: horario,cpu_tsbs_%,cpu_pigz_%   (100% = um processador lógico)
Uso: python3 monitor_gerador.py arquivo.csv   (roda até ser encerrado)"""
import os
import sys
import time

TCK = os.sysconf("SC_CLK_TCK")


def amostra():
    tsbs = pigz = 0
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/stat") as f:
                s = f.read()
        except OSError:
            continue
        nome = s[s.find("(") + 1:s.rfind(")")]
        campos = s[s.rfind(")") + 2:].split()
        ticks = int(campos[11]) + int(campos[12])  # utime + stime
        if nome.startswith("tsbs_load"):
            tsbs += ticks
        elif nome == "pigz":
            pigz += ticks
    return tsbs, pigz


with open(sys.argv[1], "w", buffering=1) as out:
    ant, t_ant = amostra(), time.time()
    while True:
        time.sleep(1)
        atual, t = amostra(), time.time()
        dt = t - t_ant
        c_tsbs = max(0, atual[0] - ant[0]) / TCK / dt * 100
        c_pigz = max(0, atual[1] - ant[1]) / TCK / dt * 100
        out.write(f"{int(t)},{c_tsbs:.1f},{c_pigz:.1f}\n")
        ant, t_ant = atual, t
