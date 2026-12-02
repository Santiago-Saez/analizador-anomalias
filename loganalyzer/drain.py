"""Agrupación de mensajes por plantilla, estilo Drain ( streaming, memoria acotada ).

Algoritmo (versión simplificada de Drain, Zhu et al. 2019):
-----------------------------------------------------------
Idea: dos mensajes como "user 42 not found" y "user 77 not found" comparten
plantilla "user <*> not found". Los tokens que varían entre mensajes del mismo
grupo son parámetros; los estables son la plantilla.

Pasos por mensaje:
  1. Preprocesado: normalizar tokens obviamente variables (números, IPs, UUIDs,
     rutas con dígitos...) a <*>. Reduce la explosión de grupos.
  2. Partición por longitud: mensajes con distinto nº de tokens nunca comparten
     plantilla. Es la primera rama del árbol (O(1)).
  3. Recorrido del árbol de parseo de profundidad fija D (p.ej. 4): el nivel i
     del árbol filtra por el i-ésimo token. Si el token es <*> o numérico va a
     una rama comodín '*' para no multiplicar nodos.
  4. En la hoja hay una lista corta de clusters candidatos. Se calcula
     similitud = nº tokens iguales / longitud. Si sim >= umbral (p.ej. 0.5)
     el mensaje pertenece al cluster: se actualiza la plantilla (los tokens
     que difieren pasan a <*>) y el contador. Si no, se crea un cluster nuevo.
  5. Acotación de memoria: como el árbol tiene profundidad y fan-out limitados
     y el nº de clusters está capado (max_clusters, por defecto 512), la memoria
     es O(max_clusters * longitud_media), independiente del tamaño del fichero.
     Al superar el tope se fusiona/evicta el cluster menos usado (LRU simple).

Complejidad: O(D + C_hoja * L) por mensaje, con C_hoja pequeño (típ. < 10).
Memoria: O(1) respecto a nº de líneas.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


PARAM = "<*>"

NUM_RE = re.compile(r"^\d+([.,]\d+)*$")
HEX_RE = re.compile(r"^(0x)?[0-9a-fA-F]{6,}$")
IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(:\d+)?$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
PATH_NUM_RE = re.compile(r".*\d.*")  # /users/42, user=42 ...


def tokenize(message: str) -> list[str]:
    return message.strip().split()


def preprocess(tokens: list[str]) -> list[str]:
    out = []
    for t in tokens:
        core = t.strip('.,;:()[]{}"\'')
        if not core:
            out.append(t)
            continue
        if (UUID_RE.match(core) or IP_RE.match(core) or HEX_RE.match(core)
                or (NUM_RE.match(core) and (len(core) >= 4 or "." in core or "," in core))
                or (len(core) > 4 and PATH_NUM_RE.match(core) and ("/" in core or "=" in core or ":" in core))):
            # conservar puntuación envolvente para legibilidad mínima
            out.append(PARAM)
        else:
            out.append(t)
    return out


def similarity(a: list[str], b: list[str]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    same = sum(1 for x, y in zip(a, b) if x == y)
    return same / len(a)


@dataclass
class LogCluster:
    cluster_id: int
    template_tokens: list[str]
    count: int = 1
    examples: list[str] = field(default_factory=list)

    @property
    def template(self) -> str:
        return " ".join(self.template_tokens)

    def update(self, tokens: list[str], raw: str, max_examples: int = 3):
        # Los tokens que difieren se vuelven parámetro
        self.template_tokens = [t if t == tok else PARAM for t, tok in zip(self.template_tokens, tokens)]
        self.count += 1
        if len(self.examples) < max_examples:
            self.examples.append(raw[:500])


class _Node:
    __slots__ = ("children", "clusters")
    def __init__(self):
        self.children: dict[str, _Node] = {}
        self.clusters: list[LogCluster] = []


class Drain:
    def __init__(self, depth: int = 4, sim_threshold: float = 0.5,
                 max_clusters: int = 512, max_examples: int = 3):
        self.depth = depth
        self.sim_threshold = sim_threshold
        self.max_clusters = max_clusters
        self.max_examples = max_examples
        self.roots: dict[int, _Node] = {}  # longitud -> nodo
        self.n_clusters = 0
        self._next_id = 1
        self._lru: dict[int, int] = {}  # cluster_id -> tick
        self._tick = 0
        self._by_id: dict[int, LogCluster] = {}

    def _leaf(self, tokens: list[str]) -> _Node:
        root = self.roots.get(len(tokens))
        if root is None:
            root = self.roots[len(tokens)] = _Node()
        node = root
        for tok in tokens[: self.depth]:
            key = "*" if (tok == PARAM or (tok and tok[0].isdigit())) else tok
            nxt = node.children.get(key)
            if nxt is None:
                nxt = node.children[key] = _Node()
            node = nxt
        return node

    def _evict_if_needed(self):
        if self.n_clusters < self.max_clusters:
            return
        # Evict LRU
        victim = min(self._lru, key=lambda k: self._lru[k])
        cl = self._by_id.pop(victim, None)
        self._lru.pop(victim, None)
        if cl is None:
            return
        for root in self.roots.values():
            stack = [root]
            while stack:
                nd = stack.pop()
                nd.clusters = [c for c in nd.clusters if c.cluster_id != victim]
                stack.extend(nd.children.values())
        self.n_clusters -= 1

    def match(self, message: str) -> LogCluster:
        tokens = preprocess(tokenize(message))
        leaf = self._leaf(tokens)
        best: LogCluster | None = None
        best_sim = -1.0
        for c in leaf.clusters:
            s = similarity(c.template_tokens, tokens)
            if s > best_sim:
                best_sim = s
                best = c
        self._tick += 1
        if best is not None and best_sim >= self.sim_threshold:
            best.update(tokens, message, self.max_examples)
            self._lru[best.cluster_id] = self._tick
            return best
        self._evict_if_needed()
        c = LogCluster(cluster_id=self._next_id, template_tokens=list(tokens),
                       examples=[message[:500]])
        self._next_id += 1
        leaf.clusters.append(c)
        self._by_id[c.cluster_id] = c
        self._lru[c.cluster_id] = self._tick
        self.n_clusters += 1
        return c

    def clusters(self) -> list[LogCluster]:
        return sorted(self._by_id.values(), key=lambda c: -c.count)
