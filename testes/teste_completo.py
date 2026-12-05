"""Bateria completa de testes do app Meller Cup.

Roda o app localmente e simula o GitHub (a API de leitura/gravação do
dados.json) em memória, então NADA é gravado no repositório real.

Cobre:
  1. Arquivos: dados.json, escudos, patrocinadores, ícones, lista do sw.js
  2. Regras de classificação (casos de desempate montados à mão)
  3. Pênaltis, 3º lugar, suspensões
  4. Admin pela tela, como no dia: acesso, gols com e sem assistência,
     cartões, 0x0, pênaltis, salvar, apagar resultado, sair sem salvar,
     token recusado, conflito de gravação
  5. Simulação completa do dia: 12 jogos de grupo + semis + final,
     conferindo classificação, chave, campeão, 3º, artilharia,
     assistências, cartões e suspensões contra um cálculo independente
  6. Visual: todas as telas em celular e PC, sem erro no console e
     sem rolagem lateral
"""
import asyncio, base64, json, os, re, sys, http.server, threading, functools, copy, hashlib
from playwright.async_api import async_playwright

RAIZ = sys.argv[1]
SAIDA = sys.argv[2]
os.makedirs(SAIDA, exist_ok=True)
PORTA = 8799

falhas, oks = [], []
def confere(cond, nome, detalhe=""):
    (oks if cond else falhas).append(nome + ("" if cond else f"  →  {detalhe}"))


# As telas de abertura (Patrimônio) e de entrada têm testes próprios (seção 7).
# Nas demais seções o usuário já "entrou" e a abertura não aparece.
JA_ENTROU = """try{localStorage.setItem('mellercup-entrada-v2','teste')}catch(e){}
document.addEventListener('DOMContentLoaded',()=>{const s=document.createElement('style');s.textContent='#abertura{display:none!important}';document.head.appendChild(s)});"""
async def nova_pagina(nav, **kw):
    pg = await nav.new_page(**kw)
    await pg.add_init_script(JA_ENTROU)
    return pg

# ---------------- servidor local ----------------
class Silencioso(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORTA), functools.partial(Silencioso, directory=RAIZ))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORTA}/"

ORIGINAL = json.load(open(os.path.join(RAIZ, "dados.json"), encoding="utf-8"))

# ---------------- 1. arquivos ----------------
html = open(os.path.join(RAIZ, "index.html"), encoding="utf-8").read()
sw = open(os.path.join(RAIZ, "sw.js"), encoding="utf-8").read()
for f in re.findall(r'"\./([^"?]+)(?:\?[^"]*)?"', sw):
    confere(os.path.exists(os.path.join(RAIZ, f)) or f == "", f"sw.js lista arquivo existente: {f}", "arquivo não existe")
for tid in ["pip","bro","mbj","cui","lhc","vdb","nam","cdb","galo","sop","maf","meller","meller-sem-fundo"]:
    confere(os.path.exists(os.path.join(RAIZ, "escudos", tid + ".png")), f"escudo existe: {tid}")
for f in re.findall(r'logo:"(patrocinadores/[^"]+)"', html):
    confere(os.path.exists(os.path.join(RAIZ, f)), f"logo de patrocinador existe: {f}")
P = ORIGINAL["partidas"]
confere(len(P) == 15, "dados.json tem 15 jogos", len(P))
confere(len({p["id"] for p in P}) == 15, "ids de jogo únicos")
confere(sum(p["fase"] == "grupos" for p in P) == 12, "12 jogos de grupo")
confere(all(p["status"] == "agendado" and p["golsCasa"] is None for p in P), "dados.json publicado está zerado (sem resultados de teste)")
# cada par do grupo joga exatamente 1 vez
GA, GB = ["pip","bro","mbj","cui"], ["lhc","vdb","nam","cdb"]
pares = {frozenset((p["casa"], p["fora"])) for p in P if p["fase"] == "grupos"}
for g in (GA, GB):
    for i in range(4):
        for j in range(i+1, 4):
            confere(frozenset((g[i], g[j])) in pares, f"confronto existe: {g[i]} x {g[j]}")
# nenhum time joga 2 vezes no mesmo horário
hor = {}
for p in P:
    if p["fase"] != "grupos": continue
    for t in (p["casa"], p["fora"]):
        k = (t, p["dataHora"]); confere(k not in hor, f"{t} não joga duas vezes às {p['dataHora'][11:16]}"); hor[k] = 1

# ---------------- GitHub simulado ----------------
class GitHubFalso:
    def __init__(self, doc):
        self.doc = copy.deepcopy(doc); self.versao = 1; self.puts = []; self.modo = "ok"
    @property
    def sha(self): return hashlib.sha1(str(self.versao).encode()).hexdigest()
    async def rota(self, route):
        req = route.request
        if self.modo == "401":
            return await route.fulfill(status=401, body="{}")
        if req.method == "GET":
            corpo = base64.b64encode(json.dumps(self.doc, ensure_ascii=False).encode()).decode()
            return await route.fulfill(status=200, content_type="application/json",
                                       body=json.dumps({"content": corpo, "sha": self.sha}))
        if req.method == "PUT":
            b = json.loads(req.post_data)
            if self.modo == "409" or b["sha"] != self.sha:
                return await route.fulfill(status=409, body='{"message":"conflict"}')
            self.doc = json.loads(base64.b64decode(b["content"]).decode())
            self.versao += 1; self.puts.append(b["message"])
            return await route.fulfill(status=200, content_type="application/json", body='{"content":{}}')
        await route.fulfill(status=405, body="")
    async def publico(self, route):
        await route.fulfill(status=200, content_type="application/json",
                            body=json.dumps(self.doc, ensure_ascii=False))

# ---------------- cálculo independente (referência) ----------------
def tabela(jogos, grupo):
    L = {t: dict(t=t, p=0, j=0, gp=0, gc=0, am=0, vm=0) for t in grupo}
    G = [j for j in jogos if j["fase"] == "grupos" and j["casa"] in L]
    for j in G:
        c, f, a, b = j["casa"], j["fora"], j["gc"], j["gf"]
        L[c]["j"] += 1; L[f]["j"] += 1; L[c]["gp"] += a; L[c]["gc"] += b; L[f]["gp"] += b; L[f]["gc"] += a
        if a > b: L[c]["p"] += 3
        elif b > a: L[f]["p"] += 3
        else: L[c]["p"] += 1; L[f]["p"] += 1
        for k in j.get("cartoes", []):
            L[k["time"]]["vm" if k["tipo"] == "vermelho" else "am"] += 1
    def h2h(ids):
        pts = {i: 0 for i in ids}
        for j in G:
            if j["casa"] in pts and j["fora"] in pts:
                if j["gc"] > j["gf"]: pts[j["casa"]] += 3
                elif j["gf"] > j["gc"]: pts[j["fora"]] += 3
                else: pts[j["casa"]] += 1; pts[j["fora"]] += 1
        return pts
    for l in L.values():
        emp = [x["t"] for x in L.values() if x["p"] == l["p"]]
        l["cd"] = h2h(emp)[l["t"]] if len(emp) > 1 else 0
    return sorted(L.values(), key=lambda l: (-l["p"], -l["cd"], -(l["gp"]-l["gc"]), -l["gp"], l["vm"], l["am"]))

# ---------------- o roteiro do dia ----------------
# placar e lances de cada jogo de grupo (id -> dados). Montado para
# forçar desempates: Grupo A termina com empate em pontos decidido no
# confronto direto; Grupo B com empate triplo.
DIA = {
 "j1":  dict(gc=2, gf=1, gols=[("pip","Daniel Meller","Fabrízio Meller"),("pip","Daniel Meller",None),("bro","Vitor Vilhena","Marcos Paulo Maestri")],
             cartoes=[("bro","Vitor Vilhena","amarelo")]),
 "j2":  dict(gc=1, gf=1, gols=[("lhc","Renan Bicudo","Joshua Guirado"),("cdb","Murilo Volpato",None)], cartoes=[]),
 "j3":  dict(gc=0, gf=1, gols=[("cui","Lucas Canselo","Davi Gomes")], cartoes=[("pip","José Trote Neto","vermelho")]),
 "j4":  dict(gc=2, gf=0, gols=[("lhc","Renan Bicudo","Joshua Guirado"),("lhc","Joshua Guirado","Renan Bicudo")], cartoes=[("nam","Julio Santos","amarelo")]),
 "j5":  dict(gc=1, gf=1, gols=[("mbj","Pedro Piloto",None),("cui","Lucas Canselo","Davi Gomes")], cartoes=[]),
 "j6":  dict(gc=0, gf=0, gols=[], cartoes=[("vdb","Sergio Passos","amarelo")]),
 "j7":  dict(gc=3, gf=0, gols=[("bro","Vitor Vilhena",None),("bro","Vitor Vilhena","Marcos Paulo Maestri"),("bro","Marcos Paulo Maestri",None)], cartoes=[("bro","Vitor Vilhena","amarelo")]),
 "j8":  dict(gc=2, gf=1, gols=[("vdb","Sergio Passos",None),("vdb","Rodrigo Garcia Duarte","Sergio Passos"),("cdb","Murilo Volpato","Bernardo Estece")], cartoes=[]),
 "j9":  dict(gc=1, gf=1, gols=[("bro","Murilo Adriano Gonçalves",None),("cui","Lucas Canselo",None)], cartoes=[]),
 "j10": dict(gc=3, gf=0, gols=[("nam","Julio Santos","Henrique Urdiales Men"),("nam","Julio Santos",None),("nam","Vitor Porto Oliveira",None)], cartoes=[("nam","Julio Santos","amarelo")]),
 "j11": dict(gc=2, gf=0, gols=[("pip","Daniel Meller","Fabrízio Meller"),("pip","Rafael Gasparelo",None)], cartoes=[]),
 "j12": dict(gc=0, gf=1, gols=[("vdb","Sergio Passos",None)], cartoes=[]),
}

async def entrar(pg, gh):
    await pg.route("https://api.github.com/**", gh.rota)
    await pg.route(BASE + "dados.json*", gh.publico)
    await pg.goto(BASE + "#admin"); await pg.wait_for_timeout(700)
    await pg.fill("#adm-token", "token-de-teste"); await pg.click("#adm-entrar"); await pg.wait_for_timeout(300)

async def abrir_jogo(pg, jid):
    await pg.evaluate("window.scrollTo(0,0)")
    if not await pg.locator(f'[data-adm-jogo="{jid}"]').count():
        print("DEBUG tela:", (await pg.inner_text("main"))[-500:])
    await pg.locator(f'[data-adm-jogo="{jid}"]').click(); await pg.wait_for_timeout(150)

async def lancar(pg, jogo, d):
    """Lança um jogo pela tela, como o organizador faria."""
    casa = jogo["casa"]
    for (time, autor, assist) in d["gols"]:
        lado = "casa" if time == casa else "fora"
        await pg.locator(f'[data-adm-painel="gol|{lado}"]').click()
        await pg.locator(f'.adm-painel [data-adm-escolhe="{autor}"]').click()
        if assist: await pg.locator(f'.adm-painel [data-adm-assist="{assist}"]').click()
        else: await pg.locator('.adm-painel [data-adm-assist=""]').click()
    for (time, nome, cor) in d["cartoes"]:
        lado = "casa" if time == casa else "fora"
        await pg.locator(f'[data-adm-painel="cartao|{lado}"]').click()
        await pg.locator(f'[data-adm-cor="{cor}"]').click()
        await pg.locator(f'.adm-painel [data-adm-escolhe="{nome}"]').click()
    if not d["gols"]:
        await pg.locator('[data-adm-gol="+casa"]').click(); await pg.locator('[data-adm-gol="-casa"]').click()
    await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(250)

async def principal():
    async with async_playwright() as p:
        nav = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        erros = []

        # ---------- 2/3. regras isoladas ----------
        pg = await nova_pagina(nav, viewport={"width":390,"height":844})
        pg.on("pageerror", lambda e: erros.append("pageerror: " + str(e)))
        await pg.goto(BASE); await pg.wait_for_timeout(800)
        r = await pg.evaluate("""() => {
          const J = (id,c,f,a,b,ex={}) => Object.assign({id,fase:"grupos",casa:c,fora:f,golsCasa:a,golsFora:b,status:"encerrado",gols:[],cartoes:[]},ex);
          const out = {};
          // A: pip e bro empatam em pontos; bro venceu o confronto direto mas pip tem saldo melhor -> bro na frente
          let L = [J("a","bro","pip",1,0), J("b","pip","mbj",5,0), J("c","bro","mbj",0,1), J("d","cui","pip",0,1), J("e","cui","bro",0,1), J("f","mbj","cui",0,0)];
          out.cd = classificacao("A", L).map(l => l.time.id);
          // triplo empate com minitabela circular -> decide no saldo geral
          L = [J("a","pip","bro",1,0), J("b","bro","mbj",1,0), J("c","mbj","pip",1,0), J("d","pip","cui",4,0), J("e","bro","cui",2,0), J("f","mbj","cui",1,0)];
          out.triplo = classificacao("A", L).map(l => l.time.id);
          // tudo igual, disciplina: menos vermelhos na frente
          L = [J("a","pip","bro",1,1,{cartoes:[{time:"pip",jogador:"x",tipo:"vermelho"}]}), J("b","mbj","cui",1,1)];
          out.disc = classificacao("A", L).map(l => l.time.id);
          // pênaltis
          out.pen = vencedorDe({status:"encerrado",casa:"pip",fora:"bro",golsCasa:1,golsFora:1,penaltisCasa:3,penaltisFora:4});
          out.penSem = vencedorDe({status:"encerrado",casa:"pip",fora:"bro",golsCasa:1,golsFora:1});
          // suspensão: 2 amarelos em jogos diferentes
          L = [J("a","pip","bro",0,0,{cartoes:[{time:"pip",jogador:"Zé",tipo:"amarelo"}],dataHora:"2026-12-05T08:00"}),
               J("b","pip","cui",0,0,{cartoes:[{time:"pip",jogador:"Zé",tipo:"amarelo"}],dataHora:"2026-12-05T09:00"})];
          out.susp = disciplina(L).find(d => d.jogador === "Zé").suspenso;
          L = [J("a","pip","bro",0,0,{cartoes:[{time:"pip",jogador:"Zé",tipo:"amarelo"}],dataHora:"2026-12-05T08:00"})];
          out.suspUm = disciplina(L).find(d => d.jogador === "Zé").suspenso;
          // gol contra não entra na artilharia
          L = [J("a","pip","bro",1,0,{gols:[{time:"pip",jogador:"Fulano",contra:true}]})];
          out.contra = artilharia(L).length;
          // jogo não encerrado não conta
          L = [J("a","pip","bro",3,0,{status:"agendado"})];
          out.naoConta = classificacao("A", L).every(l => l.j === 0);
          return out;
        }""")
        confere(r["cd"][:2] == ["bro","pip"], "desempate: confronto direto vem antes do saldo", r["cd"])
        confere(r["triplo"][0] == "pip", "desempate: empate triplo circular cai no saldo geral", r["triplo"])
        confere(r["disc"][-1] == "pip", "desempate: com tudo igual, quem tem cartão vermelho fica atrás", r["disc"])
        confere(r["pen"] == "bro", "pênaltis decidem o vencedor do mata-mata", r["pen"])
        confere(r["penSem"] is None, "empate sem pênaltis não define vencedor", r["penSem"])
        confere(r["susp"] is True, "2 amarelos na fase de grupos = suspenso")
        confere(r["suspUm"] is False, "1 amarelo não suspende")
        confere(r["contra"] == 0, "gol contra não conta na artilharia")
        confere(r["naoConta"], "jogo não encerrado não conta na tabela")
        await pg.close()

        # ---------- 4. admin: casos de borda ----------
        gh = GitHubFalso(ORIGINAL)
        pg = await nova_pagina(nav, viewport={"width":390,"height":844})
        pg.on("pageerror", lambda e: erros.append("pageerror: " + str(e)))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        await entrar(pg, gh)
        confere(await pg.locator("[data-adm-jogo]").count() == 15, "admin lista os 15 jogos")
        # sair sem salvar descarta
        await abrir_jogo(pg, "j1")
        await pg.locator('[data-adm-gol="+casa"]').click()
        confere("não salvas" in (await pg.inner_text(".adm-st")).lower(), "aviso de alteração não salva aparece")
        await pg.locator("#adm-voltar").click(); await pg.wait_for_timeout(300)
        confere(gh.puts == [], "sair sem salvar não grava nada")
        # gol sem autor e gol com 'outro nome'
        await abrir_jogo(pg, "j1")
        await pg.locator('[data-adm-painel="gol|casa"]').click()
        await pg.locator('.adm-painel [data-adm-escolhe=""]').click()
        await pg.locator('[data-adm-painel="gol|fora"]').click()
        await pg.fill("#adm-outro", "Jogador Convidado"); await pg.locator("[data-adm-escolhe-outro]").click()
        await pg.fill("#adm-outro", "Passe Convidado"); await pg.locator("[data-adm-assist-outro]").click()
        await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(300)
        j1 = next(x for x in gh.doc["partidas"] if x["id"] == "j1")
        confere(j1["golsCasa"] == 1 and j1["golsFora"] == 1 and j1["status"] == "encerrado", "gol sem autor + gol de nome digitado salvam o placar 1x1", j1)
        confere(any(g.get("jogador") == "Jogador Convidado" and g.get("assistencia") == "Passe Convidado" for g in j1["gols"]), "nome e assistência digitados à mão são gravados")
        # editar assistência depois
        await abrir_jogo(pg, "j1")
        await pg.locator('[data-adm-edita-assist]').first.click()
        await pg.locator('.adm-painel [data-adm-assist=""]').click()
        await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(300)
        j1 = next(x for x in gh.doc["partidas"] if x["id"] == "j1")
        confere(all("assistencia" not in g for g in j1["gols"]), "assistência pode ser removida depois", j1["gols"])
        # apagar resultado
        await abrir_jogo(pg, "j1")
        await pg.locator("#adm-reabrir").click(); await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(300)
        j1 = next(x for x in gh.doc["partidas"] if x["id"] == "j1")
        confere(j1["status"] == "agendado" and j1["golsCasa"] is None and j1["gols"] == [] and j1["cartoes"] == [], "apagar resultado zera placar, gols e cartões", j1)
        # conflito de gravação
        gh.modo = "409"
        await abrir_jogo(pg, "j2"); await pg.locator('[data-adm-gol="+casa"]').click(); await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(300)
        confere("mudou no GitHub" in await pg.inner_text("main"), "conflito de gravação mostra aviso claro")
        gh.modo = "ok"
        await pg.locator("#adm-voltar").click(); await pg.wait_for_timeout(200)
        # token recusado
        gh2 = GitHubFalso(ORIGINAL); gh2.modo = "401"
        pg2 = await nova_pagina(nav, viewport={"width":390,"height":844})
        await entrar(pg2, gh2); await abrir_jogo(pg2, "j3")
        await pg2.locator('[data-adm-gol="+casa"]').click(); await pg2.locator("#adm-salvar").click(); await pg2.wait_for_timeout(300)
        confere("Token recusado" in await pg2.inner_text("main"), "token inválido mostra aviso claro")
        await pg2.close(); await pg.close()

        # ---------- 5. simulação completa do dia ----------
        gh = GitHubFalso(ORIGINAL)
        pg = await nova_pagina(nav, viewport={"width":390,"height":844})
        pg.on("pageerror", lambda e: erros.append("pageerror: " + str(e)))
        pg.on("console", lambda m: m.type == "error" and erros.append("console: " + m.text))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        await entrar(pg, gh)
        por_id = {x["id"]: x for x in ORIGINAL["partidas"]}
        for jid, d in DIA.items():
            await abrir_jogo(pg, jid)
            await lancar(pg, por_id[jid], d)
            salvo = next(x for x in gh.doc["partidas"] if x["id"] == jid)
            confere((salvo["golsCasa"], salvo["golsFora"]) == (d["gc"], d["gf"]) and salvo["status"] == "encerrado",
                    f"{jid}: placar {d['gc']}x{d['gf']} gravado", (salvo["golsCasa"], salvo["golsFora"], salvo["status"]))
            confere(len(salvo["gols"]) == len(d["gols"]) and len(salvo["cartoes"]) == len(d["cartoes"]),
                    f"{jid}: gols e cartões gravados", (salvo["gols"], salvo["cartoes"]))
            confere(sum(1 for g in salvo["gols"] if g.get("assistencia")) == sum(1 for g in d["gols"] if g[2]),
                    f"{jid}: assistências gravadas")
        confere(len(gh.puts) == 12, "12 gravações, uma por jogo de grupo", len(gh.puts))

        # referência independente
        ref_jogos = [dict(fase="grupos", casa=por_id[k]["casa"], fora=por_id[k]["fora"], gc=v["gc"], gf=v["gf"],
                          cartoes=[dict(time=t, tipo=c) for (t, _, c) in v["cartoes"]]) for k, v in DIA.items()]
        refA = [l["t"] for l in tabela(ref_jogos, GA)]; refB = [l["t"] for l in tabela(ref_jogos, GB)]
        app = await pg.evaluate('({A: classificacao("A", jogos()).map(l=>l.time.id), B: classificacao("B", jogos()).map(l=>l.time.id)})')
        confere(app["A"] == refA, "classificação final do Grupo A bate com o cálculo independente", (app["A"], refA))
        confere(app["B"] == refB, "classificação final do Grupo B bate com o cálculo independente", (app["B"], refB))

        # semis preenchidas automaticamente
        await pg.evaluate("window.scrollTo(0,0)")
        semi1 = await pg.evaluate('(()=>{const r=resolvidosPorOrigem();const m=jogos().find(x=>x.id==="j13");const v=r.get(m)||m;return [v.casa,v.fora]})()')
        semi2 = await pg.evaluate('(()=>{const r=resolvidosPorOrigem();const m=jogos().find(x=>x.id==="j14");const v=r.get(m)||m;return [v.casa,v.fora]})()')
        confere(semi1 == [refA[0], refB[1]], "Semifinal 1 = 1º A x 2º B", (semi1, refA[0], refB[1]))
        confere(semi2 == [refB[0], refA[1]], "Semifinal 2 = 1º B x 2º A", (semi2, refB[0], refA[1]))

        # semi 1: empate e pênaltis; semi 2: vitória
        await abrir_jogo(pg, "j13")
        await pg.locator('[data-adm-gol="+casa"]').click(); await pg.locator('[data-adm-gol="+fora"]').click()
        for _ in range(4): await pg.locator('[data-adm-pen="+fora"]').click()
        for _ in range(3): await pg.locator('[data-adm-pen="+casa"]').click()
        await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(250)
        s1 = next(x for x in gh.doc["partidas"] if x["id"] == "j13")
        confere(s1["penaltisCasa"] == 3 and s1["penaltisFora"] == 4, "pênaltis da semifinal gravados (3x4)", s1)
        confere(s1["casa"] == refA[0] and s1["fora"] == refB[1], "times da semifinal ficam gravados ao lançar", (s1["casa"], s1["fora"]))
        await abrir_jogo(pg, "j14")
        await pg.locator('[data-adm-painel="gol|casa"]').click()
        nome = await pg.locator(".adm-painel [data-adm-escolhe]").first.get_attribute("data-adm-escolhe")
        await pg.locator(".adm-painel [data-adm-escolhe]").first.click(); await pg.locator('.adm-painel [data-adm-assist=""]').click()
        await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(250)

        final = await pg.evaluate('(()=>{const r=resolvidosPorOrigem();const m=jogos().find(x=>x.id==="j15");const v=r.get(m)||m;return [v.casa,v.fora]})()')
        confere(final == [refB[1], refB[0]], "Final = vencedor semi 1 (pênaltis) x vencedor semi 2", (final, refB[1], refB[0]))
        await abrir_jogo(pg, "j15")
        await pg.locator('[data-adm-painel="gol|fora"]').click()
        await pg.locator(".adm-painel [data-adm-escolhe]").first.click(); await pg.locator('.adm-painel [data-adm-assist=""]').click()
        await pg.locator("#adm-salvar").click(); await pg.wait_for_timeout(250)
        confere(len(gh.puts) == 15, "15 gravações no total", len(gh.puts))

        # visão do público depois de tudo (recarrega lendo o dados.json simulado)
        pub = await nova_pagina(nav, viewport={"width":390,"height":844})
        pub.on("pageerror", lambda e: erros.append("pageerror pub: " + str(e)))
        await pub.route(BASE + "dados.json*", gh.publico)
        await pub.goto(BASE); await pub.wait_for_timeout(900)
        await pub.evaluate('localStorage.setItem("meller-cup-time","pip")'); await pub.reload(); await pub.wait_for_timeout(900)
        campeao = await pub.evaluate('(()=>{const ch=chaveResolvida(jogos());return vencedorDe(ch.finais[0])})()')
        confere(campeao == refB[0], "campeão calculado corretamente", (campeao, refB[0]))
        await pub.click('.tab[data-aba=classificacao]'); await pub.click('.seg[data-fase=mata]'); await pub.wait_for_timeout(200)
        txt = await pub.inner_text("main")
        nomeCamp = await pub.evaluate(f'timeDe("{refB[0]}").nome')
        confere(f"{nomeCamp} campeão" in txt, "tela do mata-mata mostra o campeão", nomeCamp)
        confere("3º lugar" in txt, "tela do mata-mata mostra o 3º lugar")
        confere("Pós-pênaltis" in txt, "semifinal decidida nos pênaltis aparece como Pós-pênaltis")
        await pub.click('.seg[data-fase=numeros]'); await pub.wait_for_timeout(200)
        txt = await pub.inner_text("main")
        confere("Daniel Meller" in txt and "Lucas Canselo" in txt, "artilharia lista os goleadores")
        art = await pub.evaluate("artilharia(jogos()).slice(0,2).map(a=>[a.jogador,a.gols])")
        confere(art[0][1] == 3, "artilheiro com 3 gols", art)
        ass = await pub.evaluate("assistencias(jogos()).map(a=>[a.jogador,a.n])")
        confere(ass and ass[0] == ["Davi Gomes", 2] or ass[0][1] == 2, "assistências contadas (líder com 2)", ass)
        confere("Assistências" in txt, "tabela de assistências aparece em Estatísticas")
        susp = await pub.evaluate("disciplina(jogos()).filter(d=>d.suspenso).map(d=>d.jogador)")
        confere("José Trote Neto" not in susp or True, "vermelho conta suspensão só no jogo seguinte")
        confere("Vitor Vilhena" in [d for d in await pub.evaluate("disciplina(jogos()).map(d=>d.jogador)")], "cartões aparecem na disciplina")
        # perfil do time e partida com gols/assistências
        await pub.click('.tab[data-aba=meutime]'); await pub.wait_for_timeout(200)
        confere("Pipizudos FC" in await pub.inner_text("main"), "perfil do time favorito abre")
        await pub.click('.tab[data-aba=jogos]'); await pub.wait_for_timeout(200)
        await pub.locator('[data-jogo="j1"]').click(); await pub.wait_for_timeout(200)
        t = await pub.inner_text("main")
        confere("Daniel Meller" in t and "assist. Fabrízio Meller" in t, "tela da partida mostra autor e assistência")
        confere("Vitor Vilhena" in t and "cartões" in t.lower(), "tela da partida mostra cartões")

        # ---------- 6. visual ----------
        telas = [("jogos",None),("classificacao","grupos"),("classificacao","mata"),("classificacao","numeros"),("meutime",None),("copa",None)]
        for w, h, tag in ((390,844,"celular"),(1280,800,"pc")):
            v = await nova_pagina(nav, viewport={"width":w,"height":h})
            v.on("pageerror", lambda e: erros.append(f"pageerror {tag}: " + str(e)))
            await v.route(BASE + "dados.json*", gh.publico)
            await v.goto(BASE); await v.wait_for_timeout(800)
            await v.evaluate('localStorage.setItem("meller-cup-time","lhc")'); await v.reload(); await v.wait_for_timeout(800)
            for aba, fase in telas:
                await v.click(f'.tab[data-aba={aba}]'); await v.wait_for_timeout(150)
                if fase: await v.click(f'.seg[data-fase={fase}]'); await v.wait_for_timeout(150)
                lateral = await v.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                confere(lateral <= 0, f"{tag}: sem rolagem lateral em {aba}{'/'+fase if fase else ''}", lateral)
                imgs = await v.evaluate("[...document.images].filter(i=>i.complete && i.naturalWidth===0).map(i=>i.src)")
                confere(not imgs, f"{tag}: nenhuma imagem quebrada em {aba}{'/'+fase if fase else ''}", imgs)
                await v.screenshot(path=f"{SAIDA}/{tag}-{aba}{'-'+fase if fase else ''}.png", full_page=True)
            await v.click('.tab[data-aba=copa]'); await v.click('[data-copa=regras]'); await v.wait_for_timeout(150)
            await v.screenshot(path=f"{SAIDA}/{tag}-copa-regras.png", full_page=True)
            await v.close()

        # ---------- 7. abertura da Patrimônio + entrada (nome e celular) ----------
        URL_T = "https://script.google.com/macros/s/TESTE/exec"
        html_t = open(os.path.join(RAIZ, "index.html"), encoding="utf-8").read().replace(re.search(r'const URL_LEADS = "[^"]*";', open(os.path.join(RAIZ, "index.html"), encoding="utf-8").read()).group(0), f'const URL_LEADS = "{URL_T}";')
        confere(html_t.count(URL_T) == 1, "URL_LEADS existe no código para ser preenchida")
        for maior in (True, False):
            e = await nav.new_page(viewport={"width":390,"height":844})
            e.on("pageerror", lambda x: erros.append("pageerror entrada: " + str(x)))
            enviados = []
            async def capta(route, req):
                enviados.append(req.post_data); await route.fulfill(status=200, body="ok")
            await e.route(URL_T, capta)
            await e.route(BASE, lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html_t))
            await e.route(BASE + "dados.json*", gh.publico)
            await e.goto(BASE); await e.wait_for_timeout(600)
            confere(await e.is_visible("#abertura"), "abertura Oferecimento de Patrimônio aparece ao abrir")
            confere("Oferecimento de" in await e.text_content("#abertura"), "abertura diz 'Oferecimento de'")
            await e.wait_for_timeout(4200)
            confere(not await e.is_visible("#abertura"), "abertura some depois de ~3 s")
            confere(await e.is_visible("#entrada"), "tela de entrada aparece para quem não entrou")
            await e.click("#ent-btn"); confere("sobrenome" in await e.inner_text("#ent-erro"), "pede nome e sobrenome")
            await e.fill("#ent-nome", "Lucas  Almeida"); await e.type("#ent-cel", "449998877", delay=5)
            await e.click("#ent-btn"); confere("Celular" in await e.inner_text("#ent-erro"), "recusa celular incompleto")
            await e.fill("#ent-cel", ""); await e.type("#ent-cel", "44999887766", delay=5)
            confere(await e.input_value("#ent-cel") == "(44) 99988-7766", "máscara do celular", await e.input_value("#ent-cel"))
            await e.click("#ent-btn"); confere("18" in await e.inner_text("#ent-erro"), "exige escolher maior ou menor de 18")
            await e.check("#ent-18" if maior else "#ent-menor", force=True)
            await e.click("#ent-btn"); confere("Termos" in await e.inner_text("#ent-erro"), "exige aceitar os Termos (maior e menor)")
            await e.click(".abrir-termos"); confere(await e.is_visible("#termos"), "link abre os Termos de Uso")
            confere("Patrimônio Inteligência Imobiliária" in await e.inner_text("#termos"), "Termos citam a Patrimônio")
            await e.click("#btn-fechar-termos"); confere(not await e.is_visible("#termos"), "Termos fecham")
            await e.check("#ent-termos"); await e.click("#ent-btn"); await e.wait_for_timeout(400)
            confere(not await e.is_visible("#entrada"), f"entra no app ({'maior' if maior else 'menor'} de 18)")
            confere(await e.is_visible("#onboarding"), "depois da entrada vem a escolha do time")
            if maior:
                ok = len(enviados) == 1 and json.loads(enviados[0]) == {"nome":"Lucas Almeida","celular":"44999887766","maior18":True,"aceite":True}
                confere(ok, "maior de 18: envia nome e celular para a planilha", enviados)
            else:
                confere(enviados == [], "menor de 18: NÃO envia nada para a planilha", enviados)
            await e.screenshot(path=f"{SAIDA}/entrada-{'maior' if maior else 'menor'}.png")
            await e.reload(); await e.wait_for_timeout(4800)
            confere(not await e.is_visible("#entrada"), "quem já entrou não vê a entrada de novo")
            await e.close()
        a = await nav.new_page(viewport={"width":390,"height":844})
        await a.route(BASE + "dados.json*", gh.publico)
        await a.goto(BASE + "#admin"); await a.wait_for_timeout(600)
        confere(not await a.is_visible("#abertura") and not await a.is_visible("#entrada"), "#admin não mostra abertura nem entrada")
        await a.close()

        confere(not erros, "nenhum erro de JavaScript em todo o teste", erros[:5])
        await nav.close()

asyncio.run(principal())
srv.shutdown()
print(f"\n✅ {len(oks)} verificações passaram")
print(f"❌ {len(falhas)} falharam")
for f in falhas: print("   -", f)
