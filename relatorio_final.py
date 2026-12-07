#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera UM PDF (resultados/relatorio_final.pdf) comparando os bancos em
cada configuração de máquina (núcleos e RAM) testada pelo bench.sh."""
import glob
import os
import re
import statistics as st
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

PASTA = "resultados"
BRUTOS = os.path.join(PASTA, "brutos")
SAIDA = os.path.join(PASTA, "relatorio_final.pdf")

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
    while seg and seg[0]["linhas"] == 0:   # ignora a partida, antes do 1º envio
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
    cpu, ram = [], []
    if os.path.exists(caminho):
        for linha in open(caminho, errors="ignore"):
            p = linha.strip().split(",")
            if len(p) < 4 or "%" not in p[1]:
                continue
            try:
                cpu.append(float(p[1].strip().rstrip("%")))
                v = gib(p[2].split("/")[0])
                if v is not None:
                    ram.append(v)
            except (ValueError, IndexError):
                pass
    return cpu, ram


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


def carregar():
    rod = []
    for c in glob.glob(os.path.join(BRUTOS, "*_load.log")):
        nome = os.path.basename(c)[:-9]
        m = re.fullmatch(r"c(\d+)g(\d+)_(timescaledb|influx|questdb)_w(\d+)_r(\d+)", nome)
        if not m:
            continue
        r = ler_load(c)
        if r["taxa"] is None:
            continue
        base = os.path.join(BRUTOS, nome)
        r["armaz"], r["oom"] = ler_contagem(base + "_contagem.txt")
        cpu, ram = ler_stats(base + "_stats.csv")
        vals = [s["linhas"] for s in r["seg"]]
        r.update(nucleos=int(m[1]), ram=int(m[2]), banco=m[3], w=int(m[4]), rep=int(m[5]),
                 zeros=sum(1 for v in vals if v == 0), maior_zero=maior_seq_zero(vals),
                 perda=(r["total"] - r["armaz"]) if r["armaz"] is not None else None,
                 cpu_max=max(cpu) if cpu else None, cpu_med=st.mean(cpu) if cpu else None,
                 ram_max=max(ram) if ram else None)
        rod.append(r)
    return rod


def agrupar(rod):
    g = {}
    for r in rod:
        g.setdefault((r["nucleos"], r["ram"], r["banco"], r["w"]), []).append(r)
    res = {}
    for k, rs in g.items():
        tx = [r["taxa"] for r in rs]
        res[k] = {"media": st.mean(tx), "dp": st.stdev(tx) if len(tx) > 1 else 0.0,
                  "reps": len(rs), "tempo": st.mean(r["tempo"] for r in rs),
                  "perda": sum(r["perda"] or 0 for r in rs) if any(r["perda"] is not None for r in rs) else None,
                  "zeros": st.mean(r["zeros"] for r in rs),
                  "maior_zero": max(r["maior_zero"] for r in rs),
                  "cpu_max": max((r["cpu_max"] or 0) for r in rs),
                  "cpu_med": st.mean((r["cpu_med"] or 0) for r in rs),
                  "ram_max": max((r["ram_max"] or 0) for r in rs),
                  "oom": sum(1 for r in rs if r["oom"]), "rodadas": rs}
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


def tabela(fig, ret, cab, linhas, larg=None, fonte=7.6, destaque=None, alt=1.3):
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
        elif destaque and destaque(i - 1):
            c.set_facecolor("#fff3cd")
        elif i % 2 == 0:
            c.set_facecolor("#f4f6f9")
    return ax


def fmt_milhar(ax):
    ax.yaxis.set_major_formatter(lambda v, _: n(v))


# ------------------------------------------------------------ relatório
def gerar():
    rod = carregar()
    if not rod:
        raise SystemExit("Nenhuma rodada completa em resultados/brutos/.")
    G = agrupar(rod)
    info = maquina()
    perfis = sorted({(r["nucleos"], r["ram"]) for r in rod})
    bancos = [b for b in ORDEM if any(r["banco"] == b for r in rod)]
    workers = sorted({r["w"] for r in rod})
    reps = max(r["rep"] for r in rod)
    rot = {p: f"{p[0]} núcleos / {p[1]} GB" for p in perfis}

    def melhor(p, b):  # melhor média entre os níveis de conexão
        cands = [(G[(p[0], p[1], b, w)]["media"], w) for w in workers if (p[0], p[1], b, w) in G]
        return max(cands) if cands else (None, None)

    pags = []

    # ===== 1. capa =====
    fig = pagina("Benchmark de ingestão × tamanho da máquina",
                 "TimescaleDB, InfluxDB e QuestDB variando núcleos e RAM do banco")
    texto(fig, 0.91, "Objetivo: medir quantas linhas de telemetria IoT por segundo cada banco consegue\n"
          "gravar e como esse desempenho muda quando a máquina do banco ganha mais núcleos e RAM.")
    y = bloco(fig, 0.85, "Máquina hospedeira (onde tudo rodou)", [
        ("Processador", info.get("cpu", "—")),
        ("Núcleos / RAM totais", f"{info.get('nucleos', '—')} núcleos / {info.get('ram_gb', '—')} GB"),
        ("Ambiente", info.get("ambiente", "Docker")),
    ])
    y = bloco(fig, y, "Dados enviados (iguais em todos os testes)", [
        ("Gerador", "TSBS, cenário iot, seed 123"),
        ("Dispositivos simulados", "1.000 (cada um = um SGD)"),
        ("Período / frequência", "1 dia simulado, uma leitura a cada 10 s"),
        ("Total por rodada", f"{n(rod[0]['total'])} linhas (tabelas readings + diagnostics)"),
        ("Tamanho de cada envio", f"{info.get('batch', '5000')} linhas"),
    ])
    y = bloco(fig, y, "O que variou", [
        ("Configurações de máquina", " → ".join(rot[p] for p in perfis)),
        ("Conexões simultâneas", ", ".join(str(w) for w in workers)),
        ("Repetições", f"{reps} por combinação"),
        ("Rodadas no total", f"{len(rod)} ({n(sum(r['tempo'] for r in rod) / 60, 0)} min de gravação)"),
        ("Bancos", ", ".join(f"{NOMES[b]} {VERSOES[b]}" for b in bancos)),
    ])
    texto(fig, y, "Como cada configuração foi simulada: o banco roda num container Docker preso aos\n"
          "núcleos 0 a N−1 da máquina (--cpuset-cpus) e com RAM limitada (--memory). O gerador de carga\n"
          "roda nos núcleos restantes, para não roubar processador do banco. Cada configuração foi\n"
          "testada sozinha, uma de cada vez, para que uma não interfira na outra.")
    pags.append(fig)

    # ===== 2. configurações: o que mudou =====
    fig = pagina("Configurações testadas", "Quanto de núcleo e RAM o banco tinha em cada etapa e o que mudou")
    linhas, ant = [], None
    for i, p in enumerate(perfis, 1):
        if ant is None:
            mud = "configuração inicial"
        else:
            mud = (f"núcleos {ant[0]} → {p[0]} ({'+' if p[0] >= ant[0] else ''}{p[0] - ant[0]})\n"
                   f"RAM {ant[1]} → {p[1]} GB ({'+' if p[1] >= ant[1] else ''}{p[1] - ant[1]} GB)")
        linhas.append([f"Config. {i}", str(p[0]), f"{p[1]} GB", mud, f"{p[0] * 100}%"])
        ant = p
    tabela(fig, [0.06, 0.9 - 0.06 * (len(linhas) + 1), 0.88, 0.06 * (len(linhas) + 1)],
           ["Etapa", "Núcleos", "RAM", "O que mudou em relação\nà etapa anterior", "Teto de CPU\n(100% por núcleo)"],
           linhas, larg=[0.12, 0.1, 0.1, 0.42, 0.18], fonte=8.5, alt=2.2)
    ax = fig.add_axes([0.1, 0.12, 0.8, 0.38])
    xs = range(len(perfis))
    b1 = ax.bar([x - 0.2 for x in xs], [p[0] for p in perfis], 0.4, color="#2a6fdb", label="Núcleos")
    ax2 = ax.twinx()
    b2 = ax2.bar([x + 0.2 for x in xs], [p[1] for p in perfis], 0.4, color="#9b59b6", label="RAM (GB)")
    ax.bar_label(b1, fontsize=8)
    ax2.bar_label(b2, labels=[f"{p[1]} GB" for p in perfis], fontsize=8)
    ax.set_xticks(list(xs))
    ax.set_xticklabels([f"Config. {i}" for i in range(1, len(perfis) + 1)])
    ax.set_ylabel("núcleos")
    ax2.set_ylabel("RAM (GB)")
    ax2.grid(False)
    ax.set_ylim(0, max(p[0] for p in perfis) * 1.25)
    ax2.set_ylim(0, max(p[1] for p in perfis) * 1.25)
    ax.set_title("Recursos do banco em cada configuração", loc="left", weight="bold")
    ax.legend(handles=[b1, b2], loc="upper left")
    pags.append(fig)

    # ===== 3. gráfico principal =====
    fig = pagina("Velocidade × tamanho da máquina", "Linhas gravadas por segundo (média das repetições)")
    texto(fig, 0.915, "Cada linha é um banco. Se a linha sobe, o banco aproveitou os núcleos e a RAM extras;\n"
          "se fica reta, o gargalo está em outro lugar (disco, arquitetura do banco ou do gerador).\n"
          "As barras verticais mostram o menor e o maior valor das repetições.")
    alt = 0.72 / len(workers)
    for i, w in enumerate(workers):
        ax = fig.add_axes([0.12, 0.84 - (i + 1) * alt + 0.05, 0.82, alt - 0.09])
        for b in bancos:
            pts = [(p, G[(p[0], p[1], b, w)]) for p in perfis if (p[0], p[1], b, w) in G]
            if not pts:
                continue
            xs = [p[0] for p, _ in pts]
            ys = [g["media"] for _, g in pts]
            lo = [g["media"] - min(r["taxa"] for r in g["rodadas"]) for _, g in pts]
            hi = [max(r["taxa"] for r in g["rodadas"]) - g["media"] for _, g in pts]
            ax.errorbar(xs, ys, yerr=[lo, hi], marker="o", lw=2, capsize=4, color=CORES[b], label=NOMES[b])
            for x, v in zip(xs, ys):
                ax.annotate(n(v), (x, v), textcoords="offset points", xytext=(0, 7),
                            ha="center", fontsize=6.8, color=CORES[b])
        ax.set_xticks([p[0] for p in perfis])
        ax.set_xticklabels([f"{p[0]} núcleos\n{p[1]} GB" for p in perfis])
        ax.set_ylabel("linhas/s")
        ax.set_ylim(bottom=0)
        fmt_milhar(ax)
        ax.set_title(f"Com {w} conexões simultâneas", loc="left", weight="bold")
        ax.legend(fontsize=7.5, loc="lower right")
    pags.append(fig)

    # ===== 4. ganho a cada mudança =====
    fig = pagina("Quanto cada mudança de máquina rendeu",
                 "Comparação etapa a etapa, usando o melhor nível de conexões de cada banco")
    texto(fig, 0.915, "Ganho obtido: quanto a velocidade aumentou ao passar para a configuração seguinte.\n"
          "Ganho ideal: quanto aumentaria se a velocidade crescesse na mesma proporção dos núcleos.\n"
          "Eficiência = ganho obtido ÷ ganho ideal (100% = escalou perfeitamente).")
    linhas, dest = [], []
    for b in bancos:
        for a, d in zip(perfis, perfis[1:]):
            va, wa = melhor(a, b)
            vd, wd = melhor(d, b)
            if va is None or vd is None:
                continue
            ganho = 100 * (vd - va) / va
            ideal = 100 * (d[0] - a[0]) / a[0]
            linhas.append([NOMES[b], f"{a[0]}→{d[0]} núcleos\n{a[1]}→{d[1]} GB",
                           f"{n(va)}\n({wa} con.)", f"{n(vd)}\n({wd} con.)",
                           pct(ganho), pct(ideal), n(100 * ganho / ideal, 0) + "%" if ideal else "—"])
        va, _ = melhor(perfis[0], b)
        vd, _ = melhor(perfis[-1], b)
        if va and vd and len(perfis) > 1:
            ganho = 100 * (vd - va) / va
            ideal = 100 * (perfis[-1][0] - perfis[0][0]) / perfis[0][0]
            linhas.append([f"{NOMES[b]}\n(total)", f"{perfis[0][0]}→{perfis[-1][0]} núcleos\n"
                           f"{perfis[0][1]}→{perfis[-1][1]} GB", n(va), n(vd), pct(ganho), pct(ideal),
                           n(100 * ganho / ideal, 0) + "%" if ideal else "—"])
            dest.append(len(linhas) - 1)
    h = 0.033 * (len(linhas) + 1)
    tabela(fig, [0.04, 0.82 - h, 0.92, h],
           ["Banco", "Mudança", "Antes\n(linhas/s)", "Depois\n(linhas/s)", "Ganho\nobtido", "Ganho\nideal", "Eficiência"],
           linhas, larg=[0.14, 0.2, 0.15, 0.15, 0.11, 0.11, 0.12], fonte=7.4,
           destaque=lambda i: i in dest, alt=1.75)
    fig.text(0.04, 0.05, "Linhas amarelas: da menor para a maior configuração.", fontsize=7.8, color=CINZA)
    pags.append(fig)

    # ===== 5+. tabela completa (paginada, cabeçalho em toda página) =====
    cab = ["Configuração", "Banco", "Conexões", "Linhas/s\n(média ± dp)", "Duração\n(s)",
           "Perda\n(linhas)", "Travado\n(s/rodada)", "CPU máx\n(% do teto)", "RAM máx\n(do limite)", "OOM"]
    todas = []
    for p in perfis:
        for b in bancos:
            for w in workers:
                g = G.get((p[0], p[1], b, w))
                if not g:
                    continue
                todas.append([rot[p], NOMES[b], str(w), f"{n(g['media'])}\n± {n(g['dp'])}", n(g["tempo"], 0),
                              n(g["perda"]), f"{n(g['zeros'], 1)} (máx {g['maior_zero']})",
                              f"{n(g['cpu_max'])}%\n({n(100 * g['cpu_max'] / (p[0] * 100), 0)}%)",
                              f"{n(g['ram_max'], 1)} GB\nde {p[1]} GB", str(g["oom"])])
    POR = 18
    partes = [todas[i:i + POR] for i in range(0, len(todas), POR)]
    for k, parte in enumerate(partes, 1):
        fig = pagina("Tabela completa de resultados", f"Parte {k} de {len(partes)} · médias das repetições")
        if k == 1:
            texto(fig, 0.915, "Perda = linhas enviadas − linhas encontradas no banco (soma das repetições).\n"
                  "Travado = segundos sem nenhuma gravação; entre parênteses, a maior sequência.\n"
                  "CPU: 100% = um núcleo inteiro; entre parênteses, quanto do teto da configuração foi usado.\n"
                  "OOM = rodadas em que o banco morreu por falta de memória.", tam=8.2)
            topo = 0.83
        else:
            topo = 0.91
        h = 0.04 * (len(parte) + 1)
        tabela(fig, [0.03, topo - h, 0.94, h], cab, parte,
               larg=[0.13, 0.11, 0.07, 0.13, 0.08, 0.08, 0.11, 0.1, 0.1, 0.05], fonte=6.8, alt=2.0)
        pags.append(fig)

    # ===== recursos =====
    fig = pagina("Uso de CPU e RAM", "Quanto do limite de cada configuração o banco realmente usou")
    texto(fig, 0.915, "Barra perto de 100% = aquele recurso era o gargalo. Se o banco não usa todos os\n"
          "núcleos que recebeu, dar mais núcleos não o deixa mais rápido. (Valores no maior nível de conexões.)")
    wmax = max(workers)
    larg = 0.8 / len(bancos)
    for k, (campo, titulo, teto) in enumerate([("cpu_max", "CPU máxima (% do teto de núcleos)", lambda p: p[0] * 100),
                                                ("ram_max", "RAM máxima (% do limite de RAM)", lambda p: p[1])]):
        ax = fig.add_axes([0.1, 0.5 - k * 0.4, 0.84, 0.3])
        for i, b in enumerate(bancos):
            vals = [100 * G[(p[0], p[1], b, wmax)][campo] / teto(p) if (p[0], p[1], b, wmax) in G else 0
                    for p in perfis]
            pos = [j + (i - (len(bancos) - 1) / 2) * larg for j in range(len(perfis))]
            br = ax.bar(pos, vals, larg, color=CORES[b], label=NOMES[b])
            ax.bar_label(br, labels=[n(v, 0) + "%" for v in vals], fontsize=6.5, padding=2)
        ax.axhline(100, color="red", ls="--", lw=1)
        ax.set_xticks(range(len(perfis)))
        ax.set_xticklabels([rot[p] for p in perfis])
        ax.set_ylim(0, 120)
        ax.set_title(titulo, loc="left", weight="bold")
        if k == 0:
            ax.legend(ncol=3, fontsize=7.5, loc="upper right")
    pags.append(fig)

    # ===== estabilidade segundo a segundo (uma página por banco) =====
    for b in bancos:
        fig = pagina(f"Estabilidade: {NOMES[b]}",
                     f"Velocidade a cada segundo com {wmax} conexões (repetição 1) em cada configuração")
        texto(fig, 0.915, "Quedas a zero (pontos vermelhos) são segundos em que o banco travou e não gravou nada.\n"
              "A linha tracejada é a média da rodada.")
        alvo = [(p, next((r for r in rod if (r["nucleos"], r["ram"]) == p and r["banco"] == b
                          and r["w"] == wmax and r["rep"] == 1), None)) for p in perfis]
        alvo = [(p, r) for p, r in alvo if r and r["seg"]]
        ymax = max((max(s["linhas"] for s in r["seg"]) for _, r in alvo), default=1) * 1.1
        alt = 0.78 / max(1, len(alvo))
        for i, (p, r) in enumerate(alvo):
            ax = fig.add_axes([0.12, 0.85 - (i + 1) * alt + 0.04, 0.82, alt - 0.07])
            t0 = r["seg"][0]["t"] - 1
            xs = [s["t"] - t0 for s in r["seg"]]
            ys = [s["linhas"] for s in r["seg"]]
            ax.plot(xs, ys, color=CORES[b], lw=1)
            ax.fill_between(xs, ys, alpha=0.15, color=CORES[b])
            ax.axhline(r["taxa"], color="black", ls="--", lw=1)
            ax.scatter([x for x, v in zip(xs, ys) if v == 0], [0] * r["zeros"], color="red", s=6, zorder=3)
            ax.set_ylim(0, ymax)
            fmt_milhar(ax)
            ax.set_ylabel("linhas/s")
            ax.set_title(f"{rot[p]} — média {n(r['taxa'])} linhas/s · {r['zeros']} s travado",
                         loc="left", fontsize=9, weight="bold")
            if i == len(alvo) - 1:
                ax.set_xlabel("segundos desde o início da carga")
        pags.append(fig)

    # ===== conclusões =====
    fig = pagina("Resumo final", "Gerado automaticamente a partir dos números acima")
    linhas = []
    for p in perfis:
        rk = sorted(((melhor(p, b)[0] or 0, b) for b in bancos), reverse=True)
        linhas.append([rot[p]] + [f"{NOMES[b]}\n{n(v)}" for v, b in rk])
    h = 0.05 * (len(linhas) + 1)
    fig.text(0.06, 0.9, "Ranking por configuração (melhor média de linhas/s)", fontsize=11, weight="bold", color=AZUL)
    tabela(fig, [0.06, 0.88 - h, 0.88, h], ["Configuração", "1º lugar", "2º lugar", "3º lugar"][:len(bancos) + 1],
           linhas, fonte=8, alt=2.0)
    y = 0.86 - h - 0.04
    pares = []
    for b in bancos:
        va, _ = melhor(perfis[0], b)
        vd, _ = melhor(perfis[-1], b)
        perdas = sum(g["perda"] or 0 for k, g in G.items() if k[2] == b)
        ooms = sum(g["oom"] for k, g in G.items() if k[2] == b)
        trav = st.mean(g["zeros"] for k, g in G.items() if k[2] == b)
        pares.append((NOMES[b], f"{rot[perfis[0]]}: {n(va)} → {rot[perfis[-1]]}: {n(vd)} linhas/s "
                                f"({pct(100 * (vd - va) / va) if va else '—'})"))
        pares.append(("", f"perda total {n(perdas)} linhas · {ooms} quedas por memória · "
                          f"{n(trav, 1)} s travado por rodada"))
    y = bloco(fig, y, "Escalabilidade e estabilidade de cada banco", pares, larg=0.16, passo=0.022)
    texto(fig, y, "Limitações: uma única máquina física (por isso as repetições); banco e gerador de\n"
          "carga na mesma máquina, em núcleos separados; disco compartilhado entre as configurações (o\n"
          "limite foi aplicado só a CPU e RAM); InfluxDB 1.8 e TimescaleDB 2.13.1 por compatibilidade com\n"
          "o TSBS; só a ingestão (gravação) foi medida; o cenário iot simula caminhões, mapeados para SGDs;\n"
          "\"núcleos\" = processadores lógicos (threads) da máquina hospedeira.",
          tam=8.4)
    pags.append(fig)

    with PdfPages(SAIDA) as pdf:
        for i, f in enumerate(pags, 1):
            f.text(0.94, 0.02, f"Página {i} de {len(pags)}", ha="right", fontsize=7.5, color=CINZA)
            f.text(0.06, 0.02, "Benchmark de TSDBs com TSBS · gerado em " + datetime.now().strftime("%d/%m/%Y %H:%M"),
                   fontsize=7.5, color=CINZA)
            pdf.savefig(f)
            plt.close(f)
    print(f"{len(rod)} rodadas -> {SAIDA} ({len(pags)} páginas)")


if __name__ == "__main__":
    gerar()
