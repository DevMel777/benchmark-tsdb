#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera resultados3/relatorio_experimento3.pdf (experimento 3: escalabilidade
por núcleo físico, gerador fixo, 5 repetições, intervalo de confiança de 95%)."""
import glob
import math
import os
import re
import statistics as st
import sys
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

PASTA = sys.argv[1] if len(sys.argv) > 1 else "resultados3"
BRUTOS = os.path.join(PASTA, "brutos")
SAIDA = os.path.join(PASTA, "relatorio_experimento3.pdf")
AQUEC = 5        # segundos iniciais descartados na média em regime
LIMIAR = 85      # % do teto de CPU a partir do qual o recurso é considerado saturado

NOMES = {"timescaledb": "TimescaleDB", "influx": "InfluxDB", "questdb": "QuestDB",
         "timescaledb_async": "TimescaleDB sem espera de disco"}
CURTO = {"timescaledb": "TimescaleDB", "influx": "InfluxDB", "questdb": "QuestDB",
         "timescaledb_async": "Timescale (async)"}
CORES = {"timescaledb": "#2a6fdb", "influx": "#d9822b", "questdb": "#2f9e6e", "timescaledb_async": "#8fb4ef"}
VERSOES = {"timescaledb": "2.13.1 (PostgreSQL 16)", "influx": "1.8", "questdb": "latest"}
ORDEM = ["timescaledb", "influx", "questdb", "timescaledb_async"]
PRINCIPAIS = ["timescaledb", "influx", "questdb"]
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228}
A4 = (8.27, 11.69)
AZUL, CINZA = "#1f3b63", "#5b6470"
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.alpha": 0.3})


def n(x, casas=0):
    if x is None:
        return "—"
    s = f"{x:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def pct(x):
    return "—" if x is None else ("+" if x >= 0 else "") + n(x, 1) + "%"


def mediana(v):
    return st.median(v) if v else None


# ------------------------------------------------------------ leitura
def ler_kv(caminho):
    d = {}
    if os.path.exists(caminho):
        for l in open(caminho, errors="ignore"):
            if "=" in l:
                k, v = l.strip().split("=", 1)
                d[k] = v
    return d


def ler_load(caminho):
    seg, r = [], {"total": None, "tempo": None, "taxa": None}
    for linha in open(caminho, errors="ignore"):
        p = linha.strip().split(",")
        if len(p) == 7 and p[0].isdigit():
            try:
                seg.append({"t": int(p[0]), "linhas": float(p[4])})
            except ValueError:
                pass
            continue
        m = re.search(r"loaded (\d+) rows in ([\d.]+)sec with \d+ workers \(mean rate ([\d.]+)", linha)
        if m:
            r["total"], r["tempo"], r["taxa"] = int(m[1]), float(m[2]), float(m[3])
    while seg and seg[0]["linhas"] == 0:
        seg.pop(0)
    r["seg"] = seg
    return r


def ler_contagem(caminho):
    armaz, oom, espera = None, None, None
    if os.path.exists(caminho):
        linhas = open(caminho, errors="ignore").read().splitlines()
        if linhas and re.fullmatch(r"\s*\d+\s*", linhas[0]):
            armaz = int(linhas[0])
        for l in linhas:
            if l.startswith("OOMKilled="):
                oom = l.split("=", 1)[1].strip() == "true"
            if l.startswith("espera_s="):
                espera = int(l.split("=", 1)[1])
    return armaz, oom, espera


UNID = {"B": 1, "kB": 1e3, "KB": 1e3, "KiB": 1024, "MB": 1e6, "MiB": 1024**2,
        "GB": 1e9, "GiB": 1024**3, "TB": 1e12, "TiB": 1024**4}


def gib(txt):
    m = re.match(r"\s*([\d.]+)\s*([A-Za-z]+)", txt)
    return float(m[1]) * UNID.get(m[2], 1) / 1024**3 if m else None


def ler_stats(caminho):
    pts = []
    if os.path.exists(caminho):
        for linha in open(caminho, errors="ignore"):
            p = linha.strip().split(",")
            if len(p) < 4 or "%" not in p[1] or not p[0].isdigit():
                continue
            try:
                pts.append((int(p[0]), float(p[1].strip().rstrip("%")), gib(p[2].split("/")[0])))
            except (ValueError, IndexError):
                pass
    return pts


def ler_gerador(caminho):
    pts = []
    if os.path.exists(caminho):
        for linha in open(caminho, errors="ignore"):
            p = linha.strip().split(",")
            if len(p) == 3 and p[0].isdigit():
                pts.append((int(p[0]), float(p[1]), float(p[2])))
    return pts


def janela(pts, ini, fim):
    return [x for x in pts if ini + 2 <= x[0] <= fim - 2] or [x for x in pts if ini <= x[0] <= fim]


def maior_seq_zero(vals):
    maior = atual = 0
    for v in vals:
        atual = atual + 1 if v == 0 else 0
        maior = max(maior, atual)
    return maior


def carregar(info):
    rod = []
    esperado_influx = int(info["esperado_influx"]) if info.get("esperado_influx", "").isdigit() else None
    for c in glob.glob(os.path.join(BRUTOS, "*_load.log")):
        nome = os.path.basename(c)[:-9]
        m = re.fullmatch(r"c(\d+)g(\d+)l(\d+)_(timescaledb_async|timescaledb|influx|questdb)_w(\d+)_r(\d+)", nome)
        if not m:
            continue
        r = ler_load(c)
        if r["taxa"] is None or not r["seg"]:
            continue
        base = os.path.join(BRUTOS, nome)
        nc, gb, nl = int(m[1]), int(m[2]), int(m[3])
        r["armaz"], r["oom"], r["espera"] = ler_contagem(base + "_contagem.txt")
        esperado = esperado_influx if m[4] == "influx" and esperado_influx else r["total"]
        ini, fim = r["seg"][0]["t"], r["seg"][-1]["t"]
        sb = janela(ler_stats(base + "_stats.csv"), ini, fim)
        sg = janela(ler_gerador(base + "_gerador.csv"), ini, fim)
        vals = [s["linhas"] for s in r["seg"]]
        regime = vals[AQUEC:] if len(vals) > AQUEC + 3 else vals
        cpu_b = mediana([x[1] for x in sb])
        cpu_g = mediana([x[1] + x[2] for x in sg])
        ram = max((x[2] or 0 for x in sb), default=None)
        r.update(cfg=(nc, gb, nl), banco=m[4], w=int(m[5]), rep=int(m[6]),
                 regime=st.mean(regime), zeros=sum(1 for v in vals if v == 0), maior_zero=maior_seq_zero(vals),
                 esperado=esperado,
                 perda=(esperado - r["armaz"]) if r["armaz"] is not None else None,
                 cpu_b=cpu_b, cpu_b_pct=100 * cpu_b / (nc * 100) if cpu_b is not None else None,
                 cpu_g=cpu_g, cpu_g_pct=100 * cpu_g / (nl * 100) if cpu_g is not None else None,
                 ram=ram, ram_pct=100 * ram / gb if ram else None, serie_b=sb, serie_g=sg)
        rod.append(r)
    return rod


def gargalo(pb, pg):
    if pb is None or pg is None:
        return "sem dados"
    if pb >= LIMIAR and pb >= pg:
        return "BANCO"
    if pg >= LIMIAR:
        return "GERADOR"
    return "nenhum (disco/espera)"


def ic95(vals):
    k = len(vals)
    if k < 2:
        return 0.0
    return T95.get(k - 1, 2.0) * st.stdev(vals) / math.sqrt(k)


def agrupar(rod):
    g = {}
    for r in rod:
        g.setdefault((r["cfg"], r["banco"]), []).append(r)
    res = {}
    for k, rs in g.items():
        reg = [r["regime"] for r in rs]
        med = lambda campo: st.mean([r[campo] for r in rs if r[campo] is not None]) \
            if any(r[campo] is not None for r in rs) else None
        mx = lambda campo: max([r[campo] for r in rs if r[campo] is not None], default=None)
        res[k] = {"n": len(rs), "regime": st.mean(reg), "ic": ic95(reg),
                  "dp": st.stdev(reg) if len(reg) > 1 else 0.0,
                  "tsbs": st.mean(r["taxa"] for r in rs), "tempo": st.mean(r["tempo"] for r in rs),
                  "perda": mx("perda"), "perda_min": min([r["perda"] for r in rs if r["perda"] is not None], default=None),
                  "espera": med("espera"), "zeros": st.mean(r["zeros"] for r in rs),
                  "cpu_b": med("cpu_b"), "cpu_b_pct": med("cpu_b_pct"),
                  "cpu_g": med("cpu_g"), "cpu_g_pct": med("cpu_g_pct"),
                  "ram_pct": mx("ram_pct"), "ram": mx("ram"),
                  "oom": sum(1 for r in rs if r["oom"]), "rodadas": rs}
        res[k]["cv"] = 100 * res[k]["dp"] / res[k]["regime"] if res[k]["regime"] else 0
        res[k]["gargalo"] = gargalo(res[k]["cpu_b_pct"], res[k]["cpu_g_pct"])
    return res


def comparar(a, b):
    """'maior', 'menor' ou 'igual' (intervalos de 95% se sobrepõem)."""
    if a["n"] < 2 or b["n"] < 2:
        return "sem repetições"
    if b["regime"] - b["ic"] > a["regime"] + a["ic"]:
        return "maior"
    if b["regime"] + b["ic"] < a["regime"] - a["ic"]:
        return "menor"
    return "igual"


# ------------------------------------------------------------ desenho
def pagina(titulo, sub=""):
    fig = plt.figure(figsize=A4)
    fig.patches.append(plt.Rectangle((0, 0.935), 1, 0.065, transform=fig.transFigure, color=AZUL))
    fig.text(0.06, 0.968, titulo, color="white", fontsize=14, weight="bold", va="center")
    if sub:
        fig.text(0.06, 0.945, sub, color="#cfd8e6", fontsize=8.5, va="center")
    return fig


def bloco(fig, y, titulo, pares, x=0.06, larg=0.34, passo=0.02, tam=8.5):
    fig.text(x, y, titulo, fontsize=11, weight="bold", color=AZUL)
    y -= 0.026
    for rot, val in pares:
        fig.text(x, y, rot, fontsize=tam, color=CINZA)
        fig.text(x + larg, y, val, fontsize=tam)
        y -= passo
    return y - 0.01


def texto(fig, y, txt, tam=8.6, x=0.06):
    fig.text(x, y, txt, fontsize=tam, va="top", linespacing=1.55)


def tabela(fig, ret, cab, linhas, larg=None, fonte=7.6, alt=1.3, cor_cel=None, destaque=None):
    ax = fig.add_axes(ret)
    ax.axis("off")
    t = ax.table(cellText=linhas, colLabels=cab, loc="upper center", cellLoc="center", colWidths=larg)
    t.auto_set_font_size(False)
    t.set_fontsize(fonte)
    t.scale(1, alt)
    for (i, j), c in t.get_celld().items():
        c.set_edgecolor("#d0d5dc")
        if i == 0:
            c.set_facecolor(AZUL)
            c.get_text().set_color("white")
            c.get_text().set_weight("bold")
            c.set_height(c.get_height() * 1.9)
            continue
        if destaque and destaque(i - 1):
            c.set_facecolor("#fff3cd")
        elif i % 2 == 0:
            c.set_facecolor("#f4f6f9")
        if cor_cel:
            cor = cor_cel(i - 1, j)
            if cor:
                c.set_facecolor(cor)
    return ax


def fmt_milhar(ax):
    ax.yaxis.set_major_formatter(lambda v, _: n(v))


COR_GARGALO = {"BANCO": "#f8d7da", "GERADOR": "#fde2b8", "nenhum (disco/espera)": "#d9e8fb"}
COR_COMP = {"maior": "#d4edda", "menor": "#f8d7da", "igual": "#e9ecef"}


# ------------------------------------------------------------ relatório
def gerar():
    info = ler_kv(os.path.join(PASTA, "maquina.txt"))
    rod = carregar(info)
    if not rod:
        raise SystemExit(f"Nenhuma rodada completa em {BRUTOS}/.")
    G = agrupar(rod)
    cfgs = sorted({r["cfg"] for r in rod}, key=lambda c: (c[0], c[2], c[1]))
    bancos = [b for b in ORDEM if any(r["banco"] == b for r in rod)]
    princ = [b for b in PRINCIPAIS if b in bancos]
    tem_async = "timescaledb_async" in bancos and "timescaledb" in bancos
    tpc = max(1, int(info.get("nucleos", 2)) // max(1, int(info.get("fisicos", 1))))

    def fis(t):
        if t % tpc:
            return f"{t} threads"
        k = t // tpc
        return f"{k} núcleo{'s' if k > 1 else ''} físico{'s' if k > 1 else ''}"

    rot = {c: f"Banco: {fis(c[0])}\n({c[0]} threads, {c[1]} GB)" for c in cfgs}
    rot1 = {c: f"B {fis(c[0]).replace(' físicos', ' fís.').replace(' físico', ' fís.').replace('núcleos', 'núcl.').replace('núcleo', 'núcl.')} · {c[1]} GB" for c in cfgs}
    tetos = {}
    for l in open(os.path.join(PASTA, "teto_gerador.txt")) if os.path.exists(os.path.join(PASTA, "teto_gerador.txt")) else []:
        p = l.strip().split(",")
        if len(p) == 3:
            tetos[(int(p[0]), p[1])] = float(p[2])
    total = rod[0]["total"]
    reps = info.get("reps", "?")
    pags = []

    # ===== 1. capa =====
    fig = pagina(info.get("titulo", "Experimento 3"),
                 "TimescaleDB, InfluxDB e QuestDB · banco de 1 a 4 núcleos físicos · gerador de carga fixo")
    texto(fig, 0.915, "Pergunta: quanto a velocidade de gravação de cada banco aumenta quando ele ganha núcleos\n"
          "físicos e RAM, com o gerador de carga fixo e medido, e com repetições suficientes para separar\n"
          "diferenças reais de ruído?")
    y = bloco(fig, 0.83, "Máquina (física, dedicada ao teste)", [
        ("Processador", info.get("cpu", "—")),
        ("Núcleos", f"{info.get('fisicos', '—')} físicos / {info.get('nucleos', '—')} threads "
                    f"(pares de threads irmãs: {info.get('irmaos', '—')})"),
        ("RAM / disco", f"{info.get('ram_gb', '—')} GB / {info.get('disco', '—')}"),
        ("Sistema", info.get("ambiente", "—")),
    ], tam=8.2)
    y = bloco(fig, y, "Dados (iguais em todas as rodadas)", [
        ("Gerador", "TSBS, cenário iot, seed 123"),
        ("Dispositivos / período", f"{n(int(info.get('dispositivos', 1000)))} dispositivos, "
                                   f"{info.get('dias', '?')} dias simulados, leitura a cada 10 s"),
        ("Linhas por rodada", f"{n(total)} (tabelas readings + diagnostics)"),
        ("Lote / conexões", f"{info.get('batch', '5000')} linhas por envio, {info.get('workers', '8')} conexões"),
    ], tam=8.2)
    y = bloco(fig, y, "Desenho do experimento", [
        ("Variável independente", "núcleos físicos e RAM do banco (página 2)"),
        ("Gerador de carga", f"fixo: {fis(cfgs[0][2])} ({cfgs[0][2]} threads), sempre nos mesmos núcleos"),
        ("Repetições", f"{reps} por cenário (diagnóstico do disco: {info.get('diag_reps', '—')})"),
        ("Rodadas", f"{len(rod)} ({n(sum(r['tempo'] for r in rod) / 60, 0)} min de gravação)"),
        ("Bancos", ", ".join(f"{NOMES[b]} {VERSOES[b]}" for b in princ)),
    ], tam=8.2)
    texto(fig, y, "Correções em relação aos experimentos 1 e 2:\n"
          "• banco e gerador em núcleos físicos separados (antes podiam dividir o mesmo núcleo);\n"
          "• gerador de carga fixo e com o teto medido sem banco (--do-load=false);\n"
          f"• {reps} repetições e intervalo de confiança de 95%; diferenças dentro do ruído são tratadas como iguais;\n"
          "• média em regime: descarta os 5 s iniciais (pico de partida do QuestDB);\n"
          "• QuestDB contado só depois de todas as linhas ficarem visíveis;\n"
          "• InfluxDB: perda calculada contra o valor esperado (pontos duplicados e contagem por campo);\n"
          f"• período simulado de {info.get('dias', '?')} dias (rodadas mais longas, com checkpoints e compactações);\n"
          "• diagnóstico do disco: TimescaleDB também sem esperar a confirmação do disco (synchronous_commit=off).",
          tam=8)
    pags.append(fig)

    # ===== 2. cenários =====
    fig = pagina("Cenários testados", "O que o banco e o gerador de carga tinham em cada etapa e o que mudou")
    linhas, ant = [], None
    for i, c in enumerate(cfgs, 1):
        cp = ler_kv(os.path.join(BRUTOS, f"c{c[0]}g{c[1]}l{c[2]}_cpus.txt"))
        if ant is None:
            mud = "cenário inicial"
        else:
            partes = []
            if c[0] != ant[0]:
                partes.append(f"banco: {fis(ant[0])} → {fis(c[0])}")
            if c[1] != ant[1]:
                partes.append(f"RAM: {ant[1]} → {c[1]} GB ({c[1] - ant[1]:+d} GB)")
            if c[2] != ant[2]:
                partes.append(f"gerador: {fis(ant[2])} → {fis(c[2])}")
            mud = "\n".join(partes) or "igual"
        linhas.append([f"Cenário {i}", f"{fis(c[0])}\n({c[0]} threads)", f"{c[1]} GB",
                       f"{fis(c[2])}\n({c[2]} threads)",
                       f"banco: {cp.get('banco', '—')}\ngerador: {cp.get('gerador', '—')}", mud])
        ant = c
    h = 0.07 * (len(linhas) + 1)
    tabela(fig, [0.03, 0.91 - h, 0.94, h],
           ["Etapa", "Banco:\nnúcleos", "Banco:\nRAM", "Gerador:\nnúcleos", "Threads usadas (IDs)",
            "O que mudou em relação\nà etapa anterior"],
           linhas, larg=[0.1, 0.13, 0.08, 0.13, 0.26, 0.3], fonte=7.5, alt=2.6)
    ax = fig.add_axes([0.1, 0.1, 0.8, 0.86 - h - 0.13])
    xs = list(range(len(cfgs)))
    b1 = ax.bar([x - 0.27 for x in xs], [c[0] / tpc for c in cfgs], 0.27, color="#2a6fdb", label="Núcleos físicos do banco")
    b3 = ax.bar(xs, [c[2] / tpc for c in cfgs], 0.27, color="#e67e22", label="Núcleos físicos do gerador")
    ax2 = ax.twinx()
    b2 = ax2.bar([x + 0.27 for x in xs], [c[1] for c in cfgs], 0.27, color="#9b59b6", label="RAM do banco (GB)")
    ax.bar_label(b1, labels=[n(c[0] / tpc, 0) for c in cfgs], fontsize=8)
    ax.bar_label(b3, labels=[n(c[2] / tpc, 0) for c in cfgs], fontsize=8)
    ax2.bar_label(b2, labels=[f"{c[1]} GB" for c in cfgs], fontsize=8)
    ax.set_xticks(xs)
    ax.set_xticklabels([f"Cenário {i}" for i in range(1, len(cfgs) + 1)])
    ax.set_ylabel("núcleos físicos")
    ax2.set_ylabel("RAM (GB)")
    ax2.grid(False)
    ax.set_ylim(0, max(max(c[0], c[2]) / tpc for c in cfgs) * 1.35)
    ax2.set_ylim(0, max(c[1] for c in cfgs) * 1.35)
    ax.set_title("Recursos em cada cenário", loc="left", weight="bold")
    ax.legend(handles=[b1, b3, b2], loc="upper left", fontsize=7.5)
    pags.append(fig)

    # ===== 3. velocidade =====
    fig = pagina("Velocidade × núcleos físicos do banco",
                 f"Média em regime (sem os 5 s iniciais) de {reps} repetições, com intervalo de confiança de 95%")
    teto_txt = []
    for fmt, quem in (("timescaledb", "TimescaleDB"), ("influx", "InfluxDB/QuestDB")):
        v = tetos.get((cfgs[0][2], fmt))
        if v:
            teto_txt.append(f"{quem}: {n(v)} linhas/s")
    texto(fig, 0.915, "Barras verticais = intervalo de confiança de 95%. Se os intervalos de dois pontos se sobrepõem,\n"
          "a diferença entre eles NÃO é estatisticamente significativa (é ruído).\n"
          "Teto do gerador de carga sem banco (o máximo que ele consegue entregar):\n"
          + ("; ".join(teto_txt) if teto_txt else "não medido") + ".")
    ax = fig.add_axes([0.12, 0.42, 0.82, 0.4])
    xs = list(range(len(cfgs)))
    for b in bancos:
        idx = [k for k, c in enumerate(cfgs) if (c, b) in G]
        if not idx:
            continue
        gs = [G[(cfgs[k], b)] for k in idx]
        ax.errorbar(idx, [g["regime"] for g in gs], yerr=[g["ic"] for g in gs], marker="o",
                    lw=2 if b in PRINCIPAIS else 1.2, ls="-" if b in PRINCIPAIS else ":",
                    capsize=4, color=CORES[b], label=NOMES[b])
        for x, g in zip(idx, gs):
            ax.annotate(n(g["regime"]), (x, g["regime"]), textcoords="offset points", xytext=(0, 8),
                        ha="center", fontsize=6.8, color=CORES[b])
    ax.set_xticks(xs)
    ax.set_xticklabels([rot[c] for c in cfgs], fontsize=7.5)
    ax.set_ylabel("linhas/s")
    ax.set_ylim(bottom=0)
    fmt_milhar(ax)
    ax.legend(fontsize=7.5, loc="upper left")
    cab = ["Banco"] + [f"Cenário {i}" for i in range(1, len(cfgs) + 1)]
    linhas = [[CURTO[b]] + [f"{n(G[(c, b)]['regime'])}\n± {n(G[(c, b)]['ic'])}" if (c, b) in G else "—" for c in cfgs]
              for b in bancos]
    tabela(fig, [0.06, 0.08, 0.88, 0.05 * (len(linhas) + 1)], cab, linhas, fonte=7.6, alt=2.0)
    fig.text(0.06, 0.08 + 0.05 * (len(linhas) + 1) + 0.03, "Valores do gráfico (linhas/s, média ± IC 95%)",
             fontsize=9.5, weight="bold", color=AZUL)
    pags.append(fig)

    # ===== 4. ganho com significância =====
    fig = pagina("Quanto cada núcleo a mais rendeu", "Comparação etapa a etapa, com teste de significância")
    texto(fig, 0.915, "Ganho obtido: variação da média em regime. Ganho ideal: proporcional aos núcleos físicos.\n"
          "Significância: 'maior'/'menor' só quando os intervalos de 95% NÃO se sobrepõem; caso contrário,\n"
          "'igual (ruído)': a diferença não pode ser distinguida da variação entre repetições.")
    linhas, dest, comp = [], [], []
    for b in bancos:
        pares = list(zip(cfgs, cfgs[1:])) + ([(cfgs[0], cfgs[-1])] if len(cfgs) > 2 else [])
        for k, (a, d) in enumerate(pares):
            if (a, b) not in G or (d, b) not in G:
                continue
            ga, gd = G[(a, b)], G[(d, b)]
            ganho = 100 * (gd["regime"] - ga["regime"]) / ga["regime"]
            ideal = 100 * (d[0] - a[0]) / a[0] if a[0] else None
            cmp_ = comparar(ga, gd)
            linhas.append([CURTO[b] + ("\n(total)" if k == len(pares) - 1 and len(cfgs) > 2 else ""),
                           f"{fis(a[0])} → {fis(d[0])}", f"{n(ga['regime'])}\n± {n(ga['ic'])}",
                           f"{n(gd['regime'])}\n± {n(gd['ic'])}", pct(ganho), pct(ideal),
                           {"igual": "igual (ruído)"}.get(cmp_, cmp_)])
            comp.append(cmp_)
            if k == len(pares) - 1 and len(cfgs) > 2:
                dest.append(len(linhas) - 1)
    h = 0.034 * (len(linhas) + 1)
    tabela(fig, [0.03, 0.83 - h, 0.94, h],
           ["Banco", "Mudança no banco", "Antes\n(linhas/s)", "Depois\n(linhas/s)", "Ganho\nobtido",
            "Ganho\nideal", "Diferença\nsignificativa?"],
           linhas, larg=[0.17, 0.22, 0.13, 0.13, 0.1, 0.1, 0.15], fonte=7.2, alt=1.8,
           destaque=lambda i: i in dest, cor_cel=lambda i, j: COR_COMP.get(comp[i]) if j == 6 else None)
    fig.text(0.03, 0.04, "Linhas amarelas: do menor para o maior cenário. Verde = aumento real; vermelho = queda real; "
             "cinza = sem diferença real.", fontsize=7.6, color=CINZA)
    pags.append(fig)

    # ===== 5. gargalo =====
    fig = pagina("Quem foi o gargalo?", "CPU típico (mediana durante a carga) em % do teto de cada um")
    texto(fig, 0.915, f"Teto = 100% × threads recebidas. Acima de {LIMIAR}% (linha vermelha) o recurso está saturado.\n"
          "Se nem o banco nem o gerador saturam, o limite está fora da CPU: disco, log de transações ou\n"
          "espera interna do banco. A RAM é mostrada em % do limite do cenário.")
    larg = 0.8 / len(bancos)
    for k, (campo, titulo) in enumerate([("cpu_b_pct", "CPU do BANCO (% do teto)"),
                                          ("cpu_g_pct", "CPU do GERADOR DE CARGA (% do teto)"),
                                          ("ram_pct", "RAM máxima do banco (% do limite)")]):
        ax = fig.add_axes([0.1, 0.6 - k * 0.255, 0.84, 0.19])
        for i, b in enumerate(bancos):
            vals = [(G[(c, b)][campo] or 0) if (c, b) in G else 0 for c in cfgs]
            pos = [j + (i - (len(bancos) - 1) / 2) * larg for j in range(len(cfgs))]
            br = ax.bar(pos, vals, larg, color=CORES[b], label=CURTO[b])
            ax.bar_label(br, labels=[n(v, 0) + "%" for v in vals], fontsize=6, padding=1)
        ax.axhline(LIMIAR, color="red", ls="--", lw=1)
        ax.set_xticks(range(len(cfgs)))
        ax.set_xticklabels([rot1[c] for c in cfgs], fontsize=7.2)
        ax.set_ylim(0, 118)
        ax.set_title(titulo, loc="left", weight="bold", fontsize=9)
        if k == 0:
            ax.legend(ncol=len(bancos), fontsize=6.8, loc="upper right")
    pags.append(fig)

    # ===== 6. diagnóstico do disco =====
    if tem_async:
        fig = pagina("Diagnóstico: o disco limita o TimescaleDB?",
                     "TimescaleDB normal × sem esperar a confirmação do disco (synchronous_commit=off)")
        texto(fig, 0.915, "Normalmente, o PostgreSQL só confirma cada lote depois que o disco garante a gravação do log\n"
              "de transações (WAL). Com synchronous_commit=off ele não espera essa confirmação. Se a velocidade\n"
              "sobe muito, a espera pelo disco era o que limitava o TimescaleDB. (Configuração só de diagnóstico:\n"
              "em produção, pode perder as últimas transações numa queda de energia.)")
        ax = fig.add_axes([0.12, 0.45, 0.82, 0.33])
        lg = 0.38
        for i, b in enumerate(["timescaledb", "timescaledb_async"]):
            vals = [G[(c, b)]["regime"] if (c, b) in G else 0 for c in cfgs]
            ics = [G[(c, b)]["ic"] if (c, b) in G else 0 for c in cfgs]
            pos = [j + (i - 0.5) * lg for j in range(len(cfgs))]
            br = ax.bar(pos, vals, lg, yerr=ics, capsize=3, color=CORES[b], label=NOMES[b])
            ax.bar_label(br, labels=[n(v) for v in vals], fontsize=6.5, padding=3)
        ax.set_xticks(range(len(cfgs)))
        ax.set_xticklabels([rot[c] for c in cfgs], fontsize=7.5)
        fmt_milhar(ax)
        ax.set_ylabel("linhas/s (em regime)")
        ax.legend(fontsize=7.5, loc="upper left")
        linhas, comp = [], []
        for c in cfgs:
            if (c, "timescaledb") in G and (c, "timescaledb_async") in G:
                ga, gd = G[(c, "timescaledb")], G[(c, "timescaledb_async")]
                cmp_ = comparar(ga, gd)
                comp.append(cmp_)
                linhas.append([rot1[c], f"{n(ga['regime'])} ± {n(ga['ic'])}", f"{n(gd['regime'])} ± {n(gd['ic'])}",
                               pct(100 * (gd["regime"] - ga["regime"]) / ga["regime"]),
                               f"{n(ga['cpu_b_pct'], 0)}% → {n(gd['cpu_b_pct'], 0)}%",
                               {"maior": "SIM: o disco limitava", "igual": "não (diferença = ruído)",
                                "menor": "não"}.get(cmp_, cmp_)])
        if linhas:
            h = 0.045 * (len(linhas) + 1)
            tabela(fig, [0.04, 0.38 - h, 0.92, h],
                   ["Cenário", "Normal\n(linhas/s)", "Sem esperar disco\n(linhas/s)", "Diferença",
                    "CPU do banco\n(% do teto)", "Espera do disco\nlimitava?"],
                   linhas, larg=[0.17, 0.17, 0.17, 0.11, 0.15, 0.2], fonte=7.4, alt=1.9,
                   cor_cel=lambda i, j: COR_COMP.get(comp[i]) if j == 5 else None)
        pags.append(fig)

    # ===== 7. integridade dos dados =====
    fig = pagina("Integridade dos dados", "Todas as linhas enviadas foram guardadas?")
    dup = info.get("duplicados")
    texto(fig, 0.915, "Esperado: TimescaleDB e QuestDB guardam todas as linhas enviadas. No InfluxDB, o esperado já\n"
          f"desconta {n(int(dup)) if dup and dup.isdigit() else '—'} pontos duplicados nos dados (mesmo dispositivo e mesmo instante, que o InfluxDB\n"
          "sobrescreve por definição) e o efeito da contagem por campo (que ignora valores nulos).\n"
          "QuestDB: grava em segundo plano; 'espera' é quanto tempo levou, após o fim do envio, até todas as\n"
          "linhas ficarem visíveis para consulta.")
    linhas, ruim = [], []
    for c in cfgs:
        for b in bancos:
            g = G.get((c, b))
            if not g:
                continue
            r0 = g["rodadas"][0]
            p = g["perda"]
            linhas.append([rot1[c], CURTO[b], str(g["n"]), n(r0["total"]), n(r0["esperado"]),
                           n(p) if p == g["perda_min"] else f"{n(g['perda_min'])} a {n(p)}",
                           f"{n(g['espera'], 0)} s" if b == "questdb" else "—", str(g["oom"])])
            ruim.append(bool(p) or g["oom"] > 0)
    POR = 16
    for k in range(0, len(linhas), POR):
        if k:
            fig = pagina("Integridade dos dados (continuação)")
        parte = linhas[k:k + POR]
        rp = ruim[k:k + POR]
        topo = 0.8 if k == 0 else 0.91
        h = 0.035 * (len(parte) + 1)
        tabela(fig, [0.03, topo - h, 0.94, h],
               ["Cenário", "Banco", "Rodadas", "Enviadas", "Esperado\nno banco", "Perda real\n(máx.)",
                "Espera até\nvisível", "Quedas\n(OOM)"],
               parte, larg=[0.15, 0.2, 0.08, 0.12, 0.12, 0.12, 0.11, 0.08], fonte=7.2, alt=1.7,
               cor_cel=lambda i, j, rp=rp: ("#f8d7da" if rp[i] else "#d4edda") if j == 5 else None)
        pags.append(fig)

    # ===== 8. tabela completa =====
    cab = ["Cenário", "Banco", "n", "Em regime\n(média ± IC95)", "Média\nTSBS", "Variação\n(CV)",
           "CPU banco\n(% do teto)", "CPU gerador\n(% do teto)", "Travado\n(s/rodada)", "Gargalo"]
    todas, gar = [], []
    for c in cfgs:
        for b in bancos:
            g = G.get((c, b))
            if not g:
                continue
            todas.append([rot1[c], CURTO[b], str(g["n"]), f"{n(g['regime'])}\n± {n(g['ic'])}", n(g["tsbs"]),
                          n(g["cv"], 1) + "%", f"{n(g['cpu_b'])}%\n({n(g['cpu_b_pct'], 0)}%)",
                          f"{n(g['cpu_g'])}%\n({n(g['cpu_g_pct'], 0)}%)", n(g["zeros"], 1),
                          g["gargalo"].replace(" (", "\n(")])
            gar.append(g["gargalo"])
    POR = 18
    for k in range(0, len(todas), POR):
        parte, gp = todas[k:k + POR], gar[k:k + POR]
        fig = pagina("Tabela completa de resultados", f"Médias de {reps} repetições por cenário")
        if k == 0:
            texto(fig, 0.915, "Em regime = média sem os 5 s iniciais (métrica principal). Média TSBS = total ÷ duração.\n"
                  "CV = desvio-padrão ÷ média (variação entre repetições). CPU: 100% = uma thread; entre\n"
                  f"parênteses, % do teto. Gargalo: quem passou de {LIMIAR}% do próprio teto (vermelho = banco,\n"
                  "laranja = gerador, azul = nenhum dos dois: disco, log de transações ou espera).", tam=8)
            topo = 0.82
        else:
            topo = 0.91
        h = 0.04 * (len(parte) + 1)
        tabela(fig, [0.02, topo - h, 0.96, h], cab, parte,
               larg=[0.13, 0.12, 0.04, 0.13, 0.09, 0.08, 0.1, 0.1, 0.08, 0.13], fonte=6.6, alt=2.0,
               cor_cel=lambda i, j, gp=gp: COR_GARGALO.get(gp[i]) if j == 9 else None)
        pags.append(fig)

    # ===== 9. CPU e velocidade segundo a segundo =====
    for b in bancos:
        fig = pagina(f"Segundo a segundo: {NOMES[b]}",
                     "CPU do banco (cheio) e do gerador (linha laranja), em % do teto · velocidade (cinza) · repetição 1")
        texto(fig, 0.915, "Eixo esquerdo: % do teto de CPU. Eixo direito: linhas gravadas por segundo.\n"
              "Quedas da linha cinza a zero são segundos em que o banco não gravou nada.")
        alvo = [(c, next((r for r in rod if r["cfg"] == c and r["banco"] == b and r["rep"] == 1), None)) for c in cfgs]
        alvo = [(c, r) for c, r in alvo if r]
        ymax = max((max(s["linhas"] for s in r["seg"]) for _, r in alvo), default=1) * 1.1
        alt = 0.78 / max(1, len(alvo))
        for i, (c, r) in enumerate(alvo):
            ax = fig.add_axes([0.1, 0.85 - (i + 1) * alt + 0.04, 0.78, alt - 0.07])
            t0 = r["seg"][0]["t"] - 1
            if r["serie_b"]:
                ax.fill_between([x[0] - t0 for x in r["serie_b"]], [x[1] / c[0] for x in r["serie_b"]],
                                color=CORES[b], alpha=0.35, label="CPU banco")
            if r["serie_g"]:
                ax.plot([x[0] - t0 for x in r["serie_g"]], [(x[1] + x[2]) / c[2] for x in r["serie_g"]],
                        color="#e67e22", lw=1.3, label="CPU gerador")
            ax.set_ylim(0, 115)
            ax.set_ylabel("% do teto")
            ax2 = ax.twinx()
            ax2.plot([s["t"] - t0 for s in r["seg"]], [s["linhas"] for s in r["seg"]], color="#777", lw=0.6)
            ax2.set_ylim(0, ymax)
            ax2.grid(False)
            ax2.yaxis.set_major_formatter(lambda v, _: n(v / 1000) + " mil")
            ax.set_title(f"{rot1[c]} — {n(r['regime'])} linhas/s em regime · banco {n(r['cpu_b_pct'], 0)}% · "
                         f"gerador {n(r['cpu_g_pct'], 0)}% · {r['zeros']} s travado",
                         loc="left", fontsize=8.2, weight="bold")
            if i == 0:
                ax.legend(fontsize=6.8, loc="lower left")
            if i == len(alvo) - 1:
                ax.set_xlabel("segundos desde o início da carga")
        pags.append(fig)

    # ===== 10. resumo =====
    fig = pagina("Resumo e conclusões", "Gerado automaticamente a partir dos números acima")
    linhas = []
    for c in cfgs:
        rk = sorted(((G[(c, b)]["regime"], b) for b in princ if (c, b) in G), reverse=True)
        cel = []
        for i, (v, b) in enumerate(rk):
            empate = i > 0 and comparar(G[(c, rk[i - 1][1])], G[(c, b)]) == "igual"
            cel.append(f"{NOMES[b]}\n{n(v)}" + (" (empate)" if empate else ""))
        linhas.append([rot1[c]] + cel)
    h = 0.05 * (len(linhas) + 1)
    fig.text(0.06, 0.9, "Ranking por cenário (média em regime; 'empate' = dentro do intervalo de 95% do anterior)",
             fontsize=10, weight="bold", color=AZUL)
    tabela(fig, [0.06, 0.88 - h, 0.88, h], ["Cenário", "1º lugar", "2º lugar", "3º lugar"][:len(princ) + 1],
           linhas, fonte=7.8, alt=2.0)
    y = 0.85 - h - 0.03
    pares = []
    for b in princ:
        if (cfgs[0], b) not in G or (cfgs[-1], b) not in G:
            continue
        ga, gd = G[(cfgs[0], b)], G[(cfgs[-1], b)]
        ganho = 100 * (gd["regime"] - ga["regime"]) / ga["regime"]
        cmp_ = comparar(ga, gd)
        veredito = {"maior": "ESCALOU", "menor": "PIOROU", "igual": "NÃO ESCALOU (diferenças dentro do ruído)"}.get(cmp_, cmp_)
        cont = {}
        for c in cfgs:
            if (c, b) in G:
                cont[G[(c, b)]["gargalo"]] = cont.get(G[(c, b)]["gargalo"], 0) + 1
        pares.append((NOMES[b], f"{veredito}: {fis(cfgs[0][0])} {n(ga['regime'])} → {fis(cfgs[-1][0])} "
                                f"{n(gd['regime'])} linhas/s ({pct(ganho)})"))
        pares.append(("", "gargalo: " + ", ".join(f"{k} em {v}" for k, v in cont.items())
                      + f" de {sum(cont.values())} cenários · perda real máx.: {n(max(G[(c, b)]['perda'] or 0 for c in cfgs if (c, b) in G))}"))
    if tem_async:
        sim = [c for c in cfgs if (c, "timescaledb") in G and (c, "timescaledb_async") in G
               and comparar(G[(c, "timescaledb")], G[(c, "timescaledb_async")]) == "maior"]
        tot = len([c for c in cfgs if (c, "timescaledb_async") in G])
        pares.append(("Diagnóstico", f"sem esperar o disco, o TimescaleDB foi significativamente mais rápido em "
                                     f"{len(sim)} de {tot} cenários"))
    y = bloco(fig, y, "O que cada banco mostrou", pares, larg=0.15, passo=0.021, tam=8)
    texto(fig, y - 0.01, "Limitações: uma única máquina física (Ryzen 5 5600G, SSD SATA), com banco e gerador em\n"
          "núcleos físicos separados, mas compartilhando disco, memória cache L3 e controlador de memória;\n"
          "InfluxDB 1.8 e TimescaleDB 2.13.1 por compatibilidade com o TSBS; dados sintéticos (o cenário iot\n"
          "simula caminhões, mapeados para SGDs); só a ingestão (gravação) foi medida, não consultas; a RAM\n"
          f"não foi estressada com {n(int(info.get('dispositivos', 1000)))} dispositivos (para isso, aumentar o número de dispositivos).",
          tam=8.2)
    pags.append(fig)

    with PdfPages(SAIDA) as pdf:
        for i, f in enumerate(pags, 1):
            f.text(0.94, 0.02, f"Página {i} de {len(pags)}", ha="right", fontsize=7.5, color=CINZA)
            f.text(0.06, 0.02, "Benchmark de TSDBs com TSBS · experimento 3 · gerado em "
                   + datetime.now().strftime("%d/%m/%Y %H:%M"), fontsize=7.5, color=CINZA)
            pdf.savefig(f)
            plt.close(f)
    print(f"{len(rod)} rodadas -> {SAIDA} ({len(pags)} páginas)")


if __name__ == "__main__":
    gerar()
