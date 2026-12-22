"""Classificação por palavras do título. Só entra o que é de casa."""
import re
import unicodedata

KEYWORDS = {
    "cozinha": "panela frigideira cozinha pote hermetico talher faca faqueiro prato copo caneca xicara "
               "assadeira forma tempero escorredor garrafa jarra airfryer liquidificador cafeteira "
               "utensilio marmita tabua ralador espatula",
    "organização": "organizador organizadora cesto caixa gaveta prateleira cabide sapateira nicho "
                   "estante gancho armario",
    "limpeza": "mop vassoura rodo limpeza esfregao balde lixeira aspirador escova pano esponja flanela",
    "decoração": "luminaria abajur quadro vaso almofada cortina tapete espelho decorativo decorativa "
                 "decoracao cama lencol edredom manta colcha",
    "utilidades": "toalha banheiro varal ferramenta extensao umidificador ventilador lampada "
                  "suporte saboneteira dispenser casa lar",
}
CATEGORIES = tuple(KEYWORDS)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def words(text: str) -> set[str]:
    found = set(re.findall(r"[a-z0-9]+", normalize(text)))
    return found | {w[:-1] for w in found if len(w) > 3 and w.endswith("s")}


def match_category(name: str) -> str:
    """Converte 'Decoracao' em 'decoração'; vazio se não existir."""
    return next((c for c in CATEGORIES if normalize(c) == normalize(name.strip())), "")


def classify(title: str) -> str:
    found = words(title)
    hits = {c: len(found & set(terms.split())) for c, terms in KEYWORDS.items()}
    best = max(hits, key=hits.get)
    return best if hits[best] else ""


def is_excluded(title: str, terms: list[str]) -> bool:
    text = f" {' '.join(re.findall(r'[a-z0-9]+', normalize(title)))} "
    return any(f" {normalize(term)} " in text for term in terms)
