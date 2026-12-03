# Meller Cup — app instalável (PWA)

Adaptado do app da Copa Rino para a 3ª edição da Meller Cup (05/12/2026, Arena Ferrari).
São arquivos estáticos: não precisa compilar nada.

## O que tem aqui

```
index.html              o app (times, elencos, histórico e patrocinadores ficam no topo do <script>)
dados.json              os 15 jogos e resultados  ← único arquivo que muda no dia
manifest.webmanifest    nome, ícone e cores do app instalado
sw.js                   cache offline — troque VERSAO ao mexer no código ou nas imagens
icons/                  ícones (logo da Meller Cup)
escudos/                escudos dos 8 times + antigos do histórico (galo, sop, maf) + meller.png
patrocinadores/         logos dos 4 patrocinadores
CNAME                   domínio próprio (criar quando o domínio estiver definido)
```

## Ids dos times

`pip` Pipizudos FC · `bro` Brocha Juniors · `mbj` Meia Boca Juniors · `cui` Cuiudos (Grupo A, Campo A)
`lhc` Los Halcones · `vdb` Vasco da Brahma · `nam` NaMoral · `cdb` Coringas do Brioli (Grupo B, Campo B)

## Regras implementadas (regulamento oficial)

- 2 primeiros de cada grupo → semifinais 1ºA x 2ºB e 1ºB x 2ºA → final.
- Desempate: pontos → confronto direto (minitabela entre os empatados) → saldo → gols pró → menos vermelhos → menos amarelos.
- Mata-mata empatado: pênaltis (campos `penaltisCasa` / `penaltisFora`).
- 3º lugar sem jogo: pontos na fase de grupos → confronto direto → saldo.
- Cartões (`cartoes: [{time, jogador, tipo:"amarelo"|"vermelho"}]`): contam no desempate e mostram suspensões.
- Gols guardam o autor e, opcionalmente, a assistência (`assistencia`). Premiações individuais: artilheiro, líder em assistências e melhor goleiro.

## Lançar resultados no dia

Abra o endereço do app com `#admin` no fim. Na primeira vez, informe usuário/organização do GitHub,
nome do repositório e um token fine-grained com **Contents: Read and write** só neste repositório.
Toque no jogo → placar com + e −, gols por jogador, cartões e (no mata-mata empatado) pênaltis → **Salvar no app**.
O GitHub republica em ~1 minuto e todos os celulares se atualizam sozinhos.

## Testes

`testes/teste_completo.py` roda o app localmente, simula o GitHub em memória (não grava nada no repositório)
e confere arquivos, regras de desempate, pênaltis, suspensões, o admin pela tela e um dia completo de torneio
(12 jogos + semis + final), além de todas as telas no celular e no PC.

```bash
pip install playwright && playwright install chromium
python3 testes/teste_completo.py . /tmp/telas
```
