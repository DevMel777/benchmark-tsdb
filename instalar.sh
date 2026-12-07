#!/usr/bin/env bash
# =====================================================================
#  Prepara o PC para o benchmark. Pode rodar mais de uma vez:
#  o que já estiver pronto é pulado.
#  Uso:  ./instalar.sh
# =====================================================================
set -e
cd "$(dirname "$(readlink -f "$0")")"
PASTA=$(pwd)
export PATH=/usr/local/go/bin:$HOME/go/bin:$HOME/tsbs/bin:$PATH
ok()   { echo "  [ok] $*"; }
etapa(){ echo; echo "== $* =="; }

etapa "1/7 Verificando espaço em disco"
LIVRE=$(df -BG --output=avail "$PASTA" | tail -1 | tr -dc 0-9)
if [ "$LIVRE" -lt 12 ]; then
  echo "  ERRO: só $LIVRE GB livres. São necessários pelo menos 12 GB."; exit 1
fi
ok "$LIVRE GB livres"

etapa "2/7 Instalando pacotes do sistema (pede a senha)"
sudo apt-get update -qq || true
sudo apt-get install -y -qq pigz jq python3-pip git make curl wget util-linux >/dev/null
command -v docker >/dev/null || sudo apt-get install -y -qq docker.io >/dev/null
ok "pigz, jq, pip, git, make, docker"

etapa "3/7 Verificando acesso ao Docker"
sudo systemctl start docker 2>/dev/null || true
if ! docker info >/dev/null 2>&1; then
  sudo usermod -aG docker "$USER"
  echo
  echo "  ATENÇÃO: seu usuário foi adicionado ao grupo do Docker."
  echo "  Saia da sessão e entre de novo (ou reinicie o PC) e rode ./instalar.sh outra vez."
  exit 1
fi
ok "Docker funcionando sem sudo"

etapa "4/7 Go (necessário para compilar o TSBS)"
precisa_go=1
if command -v go >/dev/null; then
  V=$(go version | sed -E 's/.*go([0-9]+)\.([0-9]+).*/\1 \2/')
  set -- $V
  [ "$1" -gt 1 ] || [ "$2" -ge 20 ] && precisa_go=0
fi
if [ $precisa_go = 1 ]; then
  wget -q https://go.dev/dl/go1.22.5.linux-amd64.tar.gz -O /tmp/go.tgz
  sudo rm -rf /usr/local/go && sudo tar -C /usr/local -xzf /tmp/go.tgz && rm /tmp/go.tgz
  grep -q '/usr/local/go/bin' ~/.bashrc || \
    echo 'export PATH=$PATH:/usr/local/go/bin:$HOME/go/bin:$HOME/tsbs/bin' >> ~/.bashrc
fi
ok "$(go version)"

etapa "5/7 TSBS (download e compilação, 3 a 5 min na primeira vez)"
if [ ! -x "$HOME/tsbs/bin/tsbs_load_questdb" ]; then
  [ -d "$HOME/tsbs" ] || git clone -q https://github.com/timescale/tsbs.git "$HOME/tsbs"
  (cd "$HOME/tsbs" && make >/dev/null)
fi
for p in tsbs_generate_data tsbs_load_timescaledb tsbs_load_influx tsbs_load_questdb; do
  [ -x "$HOME/tsbs/bin/$p" ] || { echo "  ERRO: $p não foi compilado."; exit 1; }
done
ok "TSBS compilado em ~/tsbs/bin"

etapa "6/7 Gerando os dados (1.000 dispositivos, 1 dia; ~10 min na primeira vez)"
mkdir -p dados
G="--use-case=iot --seed=123 --scale=1000 --timestamp-start=2026-01-01T00:00:00Z --timestamp-end=2026-01-02T00:00:00Z --log-interval=10s"
for f in timescaledb influx; do
  if [ ! -s "dados/iot-$f.gz" ] || ! pigz -t "dados/iot-$f.gz" 2>/dev/null; then
    echo "  gerando dados/iot-$f.gz ..."
    "$HOME/tsbs/bin/tsbs_generate_data" $G --format=$f | pigz > "dados/iot-$f.gz.tmp"
    mv "dados/iot-$f.gz.tmp" "dados/iot-$f.gz"
  fi
done
ok "$(ls -sh dados/*.gz | tr '\n' ' ')"

etapa "7/7 Python (gráficos) e imagens dos bancos"
python3 -c "import matplotlib; assert tuple(map(int, matplotlib.__version__.split('.')[:2])) >= (3, 4)" 2>/dev/null || {
  python3 -m pip install --user -q --upgrade pip
  python3 -m pip install --user -q "matplotlib>=3.4"
}
ok "matplotlib $(python3 -c 'import matplotlib; print(matplotlib.__version__)')"
for img in timescale/timescaledb:2.13.1-pg16 influxdb:1.8 questdb/questdb:latest; do
  docker image inspect $img >/dev/null 2>&1 || docker pull -q $img >/dev/null
done
ok "imagens dos 3 bancos baixadas"

chmod +x bench.sh iniciar.sh status.sh
echo
echo "TUDO PRONTO. Máquina: $(nproc) processadores lógicos, $(free -g | awk '/Mem:/{print $2}') GB de RAM."
echo "Feche os outros programas e rode:  ./iniciar.sh"
