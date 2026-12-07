#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera resultados2/relatorio_experimento2.pdf: compara os bancos variando
os núcleos do BANCO e do GERADOR DE CARGA, e mostra quem foi o gargalo."""
import glob
import os
import re
import statistics as st
import sys
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

PASTA = sys.argv[1] if len(sys.argv) > 1 else "resultados2"
BRUTOS = os.path.join(PASTA, "brutos")
SAIDA = os.path.join(PASTA, "relatorio_experimento2.pdf")
AQUEC = 5        # segundos iniciais ignorados na "média em regime"
LIMIAR = 85      # % do teto de CPU a partir do qual o recurso é considerado saturado

NOMES = {"timescaledb": "TimescaleDB", "influx": "InfluxDB", "questdb": "QuestDB"}
CORES = {"timescaledb": "#2a6fdb", "influx": "#d9822b", "questdb": "#2f9e6e"}
VERSOES = {"timescaledb": "2.13.1 (PostgreSQL 16)", "influx": "1.8", "questdb": "latest"}
ORDEM = ["timescaledb", "influx", "questdb"]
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
    armaz, oom = None, None
    if os.path.exists(caminho):
        linhas = open(caminho, errors="ignore").read().splitlines()
        if linhas and re.fullmatch(r"\s*\d+\s*", linhas[0]):
            armaz = int(linhas[0])
        for l in linhas:
            if l.startswith("OOMKilled="):
                oom = l.split("=", 1)[1].strip() == "true"
    return armaz, oom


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
    """Amostras de CPU dentro do período de carga (sem os 2 s das pontas)."""
    return [x for x in pts if ini + 2 <= x[0] <= fim - 2] or [x for x in pts if ini <= x[0] <= fim]


def maior_seq_zero(vals):
    maior = atual = 0
    for v in vals:
        atual = atual + 1 if v == 0 else 0
        maior = max(maior, atual)
    return maior


def maquina():
    info = {}
    c = os.path.join(PASTA, "maquina.txt")
    if os.path.exists(c):
        for l in open(c, errors="ignore"):
            if "=" in l:
                k, v = l.strip().split("=", 1)
                info[k] = v
    return info


def cpus_cenario(c, g, l):
    d = {}
    f = os.path.join(BRUTOS, f"c{c}g{g}l{l}_cpus.txt")
    if os.path.exists(f):
        for linha in open(f):
            if "=" in linha:
                k, v = linha.strip().split("=", 1)
                d[k] = v
    return d


def carregar():
    rod = []
    for c in glob.glob(os.path.join(BRUTOS, "*_load.log")):
        nome = os.path.basename(c)[:-9]
        m = re.fullmatch(r"c(\d+)g(\d+)l(\d+)_(timescaledb|influx|questdb)_w(\d+)_r(\d+)", nome)
        if not m:
            continue
        r = ler_load(c)
        if r["taxa"] is None or not r["seg"]:
            continue
        base = os.path.join(BRUTOS, nome)
        nc, gb, nl = int(m[1]), int(m[2]), int(m[3])
        r["armaz"], r["oom"] = ler_contagem(base + "_contagem.txt")
        ini, fim = r["seg"][0]["t"], r["seg"][-1]["t"]
        sb = janela(ler_stats(base + "_stats.csv"), ini, fim)
        sg = janela(ler_gerador(base + "_gerador.csv"), ini, fim)
        vals = [s["linhas"] for s in r["seg"]]
        regime = vals[AQUEC:] if len(vals) > AQUEC + 3 else vals
        cpu_b = mediana([x[1] for x in sb])
        cpu_g = mediana([x[1] + x[2] for x in sg])
        r.update(cfg=(nc, gb, nl), banco=m[4], w=int(m[5]), rep=int(m[6]),
                 regime=st.mean(regime),
                 zeros=sum(1 for v in vals if v == 0), maior_zero=maior_seq_zero(vals),
                 perda=(r["total"] - r["armaz"]) if r["armaz"] is not None else None,
                 cpu_b=cpu_b, cpu_b_pct=100 * cpu_b / (nc * 100) if cpu_b is not None else None,
                 cpu_g=cpu_g, cpu_g_pct=100 * cpu_g / (nl * 100) if cpu_g is not None else None,
                 cpu_tsbs=mediana([x[1] for x in sg]), cpu_pigz=mediana([x[2] for x in sg]),
                 ram_max=max((x[2] or 0 for x in sb), default=None),
                 serie_b=sb, serie_g=sg)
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


def agrupar(rod):
    g = {}
    for r in rod:
        g.setdefault((r["cfg"], r["banco"], r["w"]), []).append(r)
    res = {}
    for k, rs in g.items():
        tx = [r["taxa"] for r in rs]
        med = lambda campo: st.mean([r[campo] for r in rs if r[campo] is not None]) \
            if any(r[campo] is not None for r in rs) else None
        res[k] = {"media": st.mean(tx), "dp": st.stdev(tx) if len(tx) > 1 else 0.0,
                  "regime": st.mean(r["regime"] for r in rs),
                  "tempo": st.mean(r["tempo"] for r in rs),
                  "perda": sum(r["perda"] or 0 for r in rs) if any(r["perda"] is not None for r in rs) else None,
                  "zeros": st.mean(r["zeros"] for r in rs), "maior_zero": max(r["maior_zero"] for r in rs),
                  "cpu_b": med("cpu_b"), "cpu_b_pct": med("cpu_b_pct"),
                  "cpu_g": med("cpu_g"), "cpu_g_pct": med("cpu_g_pct"),
                  "cpu_tsbs": med("cpu_tsbs"), "cpu_pigz": med("cpu_pigz"),
                  "ram_max": max((r["ram_max"] or 0) for r in rs),
                  "oom": sum(1 for r in rs if r["oom"]), "rodadas": rs}
        res[k]["gargalo"] = gargalo(res[k]["cpu_b_pct"], res[k]["cpu_g_pct"])
    return res


# ------------------------------------------------------------ desenho
def pagina(titulo, sub=""):
    fig = plt.figure(figsize=A4)
    fig.patches.append(plt.Rectangle((0, 0.935), 1, 0.065, transform=fig.transFigure, color=AZUL))
    fig.text(0.06, 0.968, titulo, color="white", fontsize=14, weight="bold", va="center")
    if sub:
        fig.text(0.06, 0.945, sub, color="#cfd8e6", fontsize=8.5, va="center")
    return fig


def bloco(fig, y, titulo, pares, x=0.06, larg=0.34, passo=0.021):
    fig.text(x, y, titulo, fontsize=11, weight="bold", color=AZUL)
    y -= 0.027
    for rot, val in pares:
        fig.text(x, y, rot, fontsize=8.6, color=CINZA)
        fig.text(x + larg, y, val, fontsize=8.6)
        y -= passo
    return y - 0.012


def texto(fig, y, txt, tam=8.8):
    fig.text(0.06, y, txt, fontsize=tam, va="top", linespacing=1.6)


def tabela(fig, ret, cab, linhas, larg=None, fonte=7.6, destaque=None, alt=1.3, cor_cel=None):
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


# ------------------------------------------------------------ relatório
def gerar():
    rod = carregar()
    if not rod:
        raise SystemExit(f"Nenhuma rodada completa em {BRUTOS}/.")
    G = agrupar(rod)
    info = maquina()
    cfgs = sorted({r["cfg"] for r in rod}, key=lambda c: (c[0], c[2], c[1]))
    bancos = [b for b in ORDEM if any(r["banco"] == b for r in rod)]
    workers = sorted({r["w"] for r in rod})
    reps = max(r["rep"] for r in rod)
    rot = {c: f"Banco {c[0]} núcl./{c[1]} GB\nGerador {c[2]} núcl." for c in cfgs}
    rot1 = {c: f"B{c[0]}/{c[1]}GB · G{c[2]}" for c in cfgs}
    fixo_banco = len({(c[0], c[1]) for c in cfgs}) == 1
    fixo_ger = len({c[2] for c in cfgs}) == 1

    def melhor(c, b, campo="media"):
        cands = [(G[(c, b, w)][campo], w) for w in workers if (c, b, w) in G]
        return max(cands) if cands else (None, None)

    pags = []

    # ===== 1. capa =====
    fig = pagina(info.get("titulo", "Experimento 2: banco × gerador de carga"),
                 "TimescaleDB, InfluxDB e QuestDB · quanto de CPU o banco e o gerador de carga usaram")
    texto(fig, 0.91, "Objetivo: descobrir, em cada cenário, se a velocidade de gravação é limitada pelo BANCO\n"
          "ou pelo GERADOR DE CARGA (o programa do TSBS que lê os dados e os envia ao banco, fazendo\n"
          "o papel dos 1.000 dispositivos). Para isso, varia-se quantos núcleos cada um recebe e mede-se\n"
          "o CPU dos dois a cada segundo.")
    y = bloco(fig, 0.79, "Máquina hospedeira", [
        ("Processador", info.get("cpu", "—")),
        ("Processadores lógicos / físicos", f"{info.get('nucleos', '—')} lógicos / {info.get('fisicos', '—')} núcleos físicos"),
        ("RAM total", f"{info.get('ram_gb', '—')} GB"),
        ("Ambiente", info.get("ambiente", "Docker")),
    ])
    y = bloco(fig, y, "Dados enviados (iguais em todos os testes)", [
        ("Gerador de carga", "TSBS (tsbs_load_*), cenário iot, seed 123"),
        ("Dispositivos / período", "1.000 dispositivos, 1 dia, uma leitura a cada 10 s"),
        ("Total por rodada", f"{n(rod[0]['total'])} linhas"),
        ("Tamanho de cada envio", f"{info.get('batch', '5000')} linhas"),
    ])
    y = bloco(fig, y, "O que variou", [
        ("Cenários", f"{len(cfgs)} (detalhes na página 2)"),
        ("Conexões simultâneas", ", ".join(str(w) for w in workers)),
        ("Repetições", f"{reps} por combinação"),
        ("Rodadas no total", f"{len(rod)} ({n(sum(r['tempo'] for r in rod) / 60, 0)} min de gravação)"),
        ("Bancos", ", ".join(f"{NOMES[b]} {VERSOES[b]}" for b in bancos)),
    ])
    texto(fig, y, "Como foi feito: os processadores lógicos foram separados por núcleo FÍSICO, de modo que\n"
          "banco e gerador nunca dividem o mesmo núcleo físico. O banco roda num container Docker preso\n"
          "aos seus processadores (--cpuset-cpus) e com RAM limitada (--memory); o gerador roda preso aos\n"
          "dele (taskset). O CPU do banco vem do docker stats; o do gerador, da soma dos processos\n"
          "tsbs_load e pigz (descompactação), medidos a cada segundo.", tam=8.6)
    pags.append(fig)

    # ===== 2. cenários =====
    fig = pagina("Cenários testados", "Recursos do banco e do gerador de carga em cada etapa e o que mudou")
    linhas, ant = [], None
    for i, c in enumerate(cfgs, 1):
        cp = cpus_cenario(*c)
        if ant is None:
            mud = "cenário inicial"
        else:
            partes = []
            if c[0] != ant[0]:
                partes.append(f"banco {ant[0]} → {c[0]} núcl. ({c[0] - ant[0]:+d})")
            if c[1] != ant[1]:
                partes.append(f"RAM {ant[1]} → {c[1]} GB ({c[1] - ant[1]:+d})")
            if c[2] != ant[2]:
                partes.append(f"gerador {ant[2]} → {c[2]} núcl. ({c[2] - ant[2]:+d})")
            mud = "\n".join(partes) or "igual"
        linhas.append([f"Cenário {i}", str(c[0]), f"{c[1]} GB", str(c[2]),
                       f"banco: {cp.get('banco', '—')}\ngerador: {cp.get('gerador', '—')}", mud])
        ant = c
    h = 0.065 * (len(linhas) + 1)
    tabela(fig, [0.03, 0.91 - h, 0.94, h],
           ["Etapa", "Núcleos\ndo banco", "RAM do\nbanco", "Núcleos do\ngerador",
            "Processadores lógicos\nusados (IDs)", "O que mudou em relação\nà etapa anterior"],
           linhas, larg=[0.1, 0.09, 0.09, 0.1, 0.3, 0.3], fonte=7.6, alt=2.5)
    ax = fig.add_axes([0.1, 0.1, 0.8, 0.86 - h - 0.12])
    xs = list(range(len(cfgs)))
    b1 = ax.bar([x - 0.27 for x in xs], [c[0] for c in cfgs], 0.27, color="#2a6fdb", label="Núcleos do banco")
    b3 = ax.bar([x for x in xs], [c[2] for c in cfgs], 0.27, color="#e67e22", label="Núcleos do gerador")
    ax2 = ax.twinx()
    b2 = ax2.bar([x + 0.27 for x in xs], [c[1] for c in cfgs], 0.27, color="#9b59b6", label="RAM do banco (GB)")
    ax.bar_label(b1, fontsize=8)
    ax.bar_label(b3, fontsize=8)
    ax2.bar_label(b2, labels=[f"{c[1]} GB" for c in cfgs], fontsize=8)
    ax.set_xticks(xs)
    ax.set_xticklabels([f"Cenário {i}" for i in range(1, len(cfgs) + 1)])
    ax.set_ylabel("núcleos (processadores lógicos)")
    ax2.set_ylabel("RAM (GB)")
    ax2.grid(False)
    ax.set_ylim(0, max(max(c[0], c[2]) for c in cfgs) * 1.3)
    ax2.set_ylim(0, max(c[1] for c in cfgs) * 1.3)
    ax.set_title("Recursos em cada cenário", loc="left", weight="bold")
    ax.legend(handles=[b1, b3, b2], loc="upper left", fontsize=7.5)
    pags.append(fig)

    # ===== 3. velocidade =====
    fig = pagina("Velocidade em cada cenário", "Linhas gravadas por segundo (média das repetições)")
    expl = "Cada linha é um banco. "
    if fixo_banco:
        expl += ("Como o banco tem sempre os mesmos recursos, se a velocidade SOBE quando o\n"
                 "gerador ganha núcleos, o gargalo era o gerador; se fica RETA, o gargalo é o banco.")
    elif fixo_ger:
        expl += ("Como o gerador tem sempre os mesmos núcleos, se a velocidade SOBE quando o\n"
                 "banco ganha núcleos, o gargalo era o banco; se fica RETA, é o gerador ou o disco.")
    else:
        expl += "Banco e gerador variam ao mesmo tempo; veja a página 'Quem foi o gargalo'."
    texto(fig, 0.915, expl + "\nTracejado: média em regime (sem os primeiros 5 s). Barras: menor e maior repetição.")
    alt = 0.72 / len(workers)
    for i, w in enumerate(workers):
        ax = fig.add_axes([0.12, 0.83 - (i + 1) * alt + 0.05, 0.82, alt - 0.1])
        for b in bancos:
            idx = [k for k, c in enumerate(cfgs) if (c, b, w) in G]
            if not idx:
                continue
            gs = [G[(cfgs[k], b, w)] for k in idx]
            ys = [g["media"] for g in gs]
            lo = [g["media"] - min(r["taxa"] for r in g["rodadas"]) for g in gs]
            hi = [max(r["taxa"] for r in g["rodadas"]) - g["media"] for g in gs]
            ax.errorbar(idx, ys, yerr=[lo, hi], marker="o", lw=2, capsize=4, color=CORES[b], label=NOMES[b])
            ax.plot(idx, [g["regime"] for g in gs], ls="--", lw=1, color=CORES[b])
            for x, v in zip(idx, ys):
                ax.annotate(n(v), (x, v), textcoords="offset points", xytext=(0, 7),
                            ha="center", fontsize=6.8, color=CORES[b])
        ax.set_xticks(range(len(cfgs)))
        ax.set_xticklabels([rot[c] for c in cfgs], fontsize=7.5)
        ax.set_ylabel("linhas/s")
        ax.set_ylim(bottom=0)
        fmt_milhar(ax)
        ax.set_title(f"Com {w} conexões simultâneas", loc="left", weight="bold")
        ax.legend(fontsize=7.5, loc="lower right")
    pags.append(fig)

    # ===== 4. quem foi o gargalo (gráficos) =====
    for w in workers:
        fig = pagina("Quem foi o gargalo: banco ou gerador?",
                     f"CPU típico (mediana durante a carga) em % do teto de cada um · {w} conexões")
        texto(fig, 0.915, f"Teto = 100% × núcleos recebidos. Acima de {LIMIAR}% (linha vermelha) o recurso está\n"
              "saturado, ou seja, é ele que limita a velocidade. Se nenhum dos dois chega lá, o limite está\n"
              "em outro lugar (disco, rede local ou espera interna do banco).")
        larg = 0.8 / len(bancos)
        for k, (campo, titulo) in enumerate([("cpu_b_pct", "CPU do BANCO (% do teto do banco)"),
                                              ("cpu_g_pct", "CPU do GERADOR DE CARGA (% do teto do gerador)")]):
            ax = fig.add_axes([0.1, 0.5 - k * 0.4, 0.84, 0.3])
            for i, b in enumerate(bancos):
                vals = [(G[(c, b, w)][campo] or 0) if (c, b, w) in G else 0 for c in cfgs]
                pos = [j + (i - (len(bancos) - 1) / 2) * larg for j in range(len(cfgs))]
                br = ax.bar(pos, vals, larg, color=CORES[b], label=NOMES[b])
                ax.bar_label(br, labels=[n(v, 0) + "%" for v in vals], fontsize=6.5, padding=2)
            ax.axhline(LIMIAR, color="red", ls="--", lw=1)
            ax.set_xticks(range(len(cfgs)))
            ax.set_xticklabels([rot[c] for c in cfgs], fontsize=7.5)
            ax.set_ylim(0, 120)
            ax.set_title(titulo, loc="left", weight="bold")
            if k == 0:
                ax.legend(ncol=3, fontsize=7.5, loc="upper right")
        pags.append(fig)

    # ===== 5. tabela completa =====
    cab = ["Cenário", "Banco", "Con.", "Linhas/s\n(média ± dp)", "Em regime\n(sem 5 s)", "Perda\n(linhas)",
           "CPU banco\n(% do teto)", "CPU gerador\n(% do teto)", "tsbs / pigz\n(% de 1 núcl.)", "Gargalo"]
    todas, gar = [], []
    for c in cfgs:
        for b in bancos:
            for w in workers:
                g = G.get((c, b, w))
                if not g:
                    continue
                todas.append([rot1[c], NOMES[b], str(w), f"{n(g['media'])}\n± {n(g['dp'])}", n(g["regime"]),
                              n(g["perda"]), f"{n(g['cpu_b'])}%\n({n(g['cpu_b_pct'], 0)}%)",
                              f"{n(g['cpu_g'])}%\n({n(g['cpu_g_pct'], 0)}%)",
                              f"{n(g['cpu_tsbs'])} / {n(g['cpu_pigz'])}", g["gargalo"].replace(" (", "\n(")])
                gar.append(g["gargalo"])
    POR = 18
    partes = [(todas[i:i + POR], gar[i:i + POR]) for i in range(0, len(todas), POR)]
    for k, (parte, gp) in enumerate(partes, 1):
        fig = pagina("Tabela completa de resultados", f"Parte {k} de {len(partes)} · médias das repetições")
        if k == 1:
            texto(fig, 0.915, "Cenário: B = núcleos/RAM do banco, G = núcleos do gerador. Em regime = média sem os 5 s iniciais.\n"
                  "CPU: 100% = um processador lógico; entre parênteses, % do teto (núcleos recebidos × 100%).\n"
                  "tsbs / pigz: CPU do envio e da descompactação, as duas partes do gerador de carga.\n"
                  f"Gargalo: quem passou de {LIMIAR}% do próprio teto (vermelho = banco, laranja = gerador,\n"
                  "azul = nenhum dos dois: disco, rede local ou espera interna).", tam=8)
            topo = 0.81
        else:
            topo = 0.91
        h = 0.04 * (len(parte) + 1)
        tabela(fig, [0.02, topo - h, 0.96, h], cab, parte,
               larg=[0.11, 0.1, 0.05, 0.12, 0.09, 0.08, 0.1, 0.1, 0.1, 0.13], fonte=6.6, alt=2.0,
               cor_cel=lambda i, j, gp=gp: COR_GARGALO.get(gp[i]) if j == 9 else None)
        pags.append(fig)

    # ===== 6. CPU segundo a segundo (banco × gerador) =====
    wref = workers[0]
    for b in bancos:
        fig = pagina(f"CPU segundo a segundo: {NOMES[b]}",
                     f"Banco (cheio) × gerador de carga (linha) · {wref} conexões · repetição 1")
        texto(fig, 0.915, "Eixo esquerdo: % do teto de cada um. Quem fica colado em 100% é o gargalo.\n"
              "Eixo direito (cinza): linhas gravadas por segundo.")
        alvo = [(c, next((r for r in rod if r["cfg"] == c and r["banco"] == b and r["w"] == wref
                          and r["rep"] == 1), None)) for c in cfgs]
        alvo = [(c, r) for c, r in alvo if r]
        alt = 0.78 / max(1, len(alvo))
        for i, (c, r) in enumerate(alvo):
            ax = fig.add_axes([0.1, 0.85 - (i + 1) * alt + 0.04, 0.8, alt - 0.07])
            t0 = r["seg"][0]["t"] - 1
            if r["serie_b"]:
                ax.fill_between([x[0] - t0 for x in r["serie_b"]], [100 * x[1] / (c[0] * 100) for x in r["serie_b"]],
                                color=CORES[b], alpha=0.35, label="banco")
            if r["serie_g"]:
                ax.plot([x[0] - t0 for x in r["serie_g"]], [100 * (x[1] + x[2]) / (c[2] * 100) for x in r["serie_g"]],
                        color="#e67e22", lw=1.4, label="gerador")
            ax.set_ylim(0, 115)
            ax.set_ylabel("% do teto")
            ax2 = ax.twinx()
            ax2.plot([s["t"] - t0 for s in r["seg"]], [s["linhas"] for s in r["seg"]], color="#888", lw=0.7)
            ax2.set_ylim(bottom=0)
            ax2.grid(False)
            ax2.yaxis.set_major_formatter(lambda v, _: n(v / 1000) + " mil")
            ax.set_title(f"{rot1[c]} — {n(r['taxa'])} linhas/s · banco {n(r['cpu_b_pct'], 0)}% · "
                         f"gerador {n(r['cpu_g_pct'], 0)}% → {gargalo(r['cpu_b_pct'], r['cpu_g_pct'])}",
                         loc="left", fontsize=8.5, weight="bold")
            if i == 0:
                ax.legend(fontsize=7, loc="lower left")
            if i == len(alvo) - 1:
                ax.set_xlabel("segundos desde o início da carga")
        pags.append(fig)

    # ===== 7. resumo =====
    fig = pagina("Resumo final", "Gerado automaticamente a partir dos números acima")
    linhas = []
    for c in cfgs:
        rk = sorted(((melhor(c, b, "regime")[0] or 0, b) for b in bancos), reverse=True)
        linhas.append([rot1[c]] + [f"{NOMES[b]}\n{n(v)}" for v, b in rk])
    h = 0.05 * (len(linhas) + 1)
    fig.text(0.06, 0.9, "Ranking por cenário (melhor média em regime, linhas/s)", fontsize=11, weight="bold", color=AZUL)
    tabela(fig, [0.06, 0.88 - h, 0.88, h], ["Cenário", "1º lugar", "2º lugar", "3º lugar"][:len(bancos) + 1],
           linhas, fonte=8, alt=2.0)
    y = 0.86 - h - 0.04
    pares = []
    for b in bancos:
        va = melhor(cfgs[0], b)[0]
        vd = melhor(cfgs[-1], b)[0]
        cont = {}
        for (c, bb, w), g in G.items():
            if bb == b:
                cont[g["gargalo"]] = cont.get(g["gargalo"], 0) + 1
        pares.append((NOMES[b], f"{rot1[cfgs[0]]}: {n(va)} → {rot1[cfgs[-1]]}: {n(vd)} linhas/s "
                                f"({pct(100 * (vd - va) / va) if va else '—'})"))
        pares.append(("", "gargalo: " + ", ".join(f"{k} em {v}" for k, v in sorted(cont.items(), key=lambda x: -x[1]))
                      + f" de {sum(cont.values())} combinações"))
    y = bloco(fig, y, "O que cada banco mostrou", pares, larg=0.16, passo=0.022)
    texto(fig, y, "Como ler: se a velocidade de um banco aumenta quando só o gerador ganha núcleos, o\n"
          "resultado anterior media o gerador, e não o banco. Bancos que já usam ~100% do próprio teto\n"
          "não ganham nada com um gerador mais forte.\n\n"
          "Limitações: banco e gerador na mesma máquina (em núcleos físicos separados); disco e memória\n"
          "cache compartilhados; InfluxDB 1.8 e TimescaleDB 2.13.1 por compatibilidade com o TSBS;\n"
          "\"núcleos\" = processadores lógicos (2 por núcleo físico); só a ingestão foi medida.", tam=8.4)
    pags.append(fig)

    with PdfPages(SAIDA) as pdf:
        for i, f in enumerate(pags, 1):
            f.text(0.94, 0.02, f"Página {i} de {len(pags)}", ha="right", fontsize=7.5, color=CINZA)
            f.text(0.06, 0.02, "Benchmark de TSDBs com TSBS · experimento 2 · gerado em "
                   + datetime.now().strftime("%d/%m/%Y %H:%M"), fontsize=7.5, color=CINZA)
            pdf.savefig(f)
            plt.close(f)
    print(f"{len(rod)} rodadas -> {SAIDA} ({len(pags)} páginas)")


if __name__ == "__main__":
    gerar()
