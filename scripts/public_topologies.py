"""Extract public microservice call graphs into benchmarks/public/.

    python -m scripts.public_topologies            # open-source applications
    python -m scripts.public_topologies --alibaba  # also derive the Alibaba trace graphs

Application graphs are read from the source of each project at a pinned commit and
written to benchmarks/public/*.yaml. The Alibaba traces are released for research
and study use without a redistribution licence, so their graphs are derived into
.bench-data/ and never committed.
"""

from __future__ import annotations

import csv
import re
import subprocess
import sys
import tarfile
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import yaml

OUT = Path("benchmarks/public")
CACHE = Path(".bench-data")
STORE = re.compile(r"mongo|redis|memcache|rabbitmq|mysql|(^|-)db$")

# name: (repository, commit, licence)
SOURCES = {
    "online-boutique": (
        "https://github.com/GoogleCloudPlatform/microservices-demo",
        "c7cb6d5bfd6ea3aed768634ebbcb98cb7a523712", "Apache-2.0"),
    "deathstarbench": (
        "https://github.com/delimitrou/DeathStarBench",
        "6ecb09706140f8730b5385c08f1386c654c3c526", "Apache-2.0"),
    "train-ticket": (
        "https://github.com/FudanSELab/train-ticket",
        "313886e99befb94be6cd45f085c98e0019f59829", "Apache-2.0"),
    "sock-shop-front-end": (
        "https://github.com/microservices-demo/front-end",
        "52dee656f4423be041619bbb090205f912e00113", "Apache-2.0"),
    "sock-shop-orders": (
        "https://github.com/microservices-demo/orders",
        "546a10c92d1ff9998c21f3849f5b95a0f14430a0", "Apache-2.0"),
    "sock-shop-carts": (
        "https://github.com/microservices-demo/carts",
        "f4e80051668c6a83359c41b03a27baefa590adc8", "Apache-2.0"),
    "sock-shop-shipping": (
        "https://github.com/microservices-demo/shipping",
        "9c0fbfa31895dd029d44d3434de93f64cd71f87b", "Apache-2.0"),
    "sock-shop-catalogue": (
        "https://github.com/microservices-demo/catalogue",
        "925e08ee17c28b94b87160e1ae5e03da7f61cf84", "Apache-2.0"),
    "sock-shop-user": (
        "https://github.com/microservices-demo/user",
        "e1a79e77860734cacc3f64cabff1487e22a442a4", "Apache-2.0"),
}
ALIBABA = {
    "alibaba-2021": (
        "http://aliopentrace.oss-cn-beijing.aliyuncs.com/v2021MicroservicesTraces/"
        "MSCallGraph/MSCallGraph_0.tar.gz",
        {"trace": "traceid", "rpc": "rpcid", "kind": "rpctype", "um": "um", "dm": "dm"}),
    "alibaba-2022": (
        "https://aliopentrace.oss-cn-beijing.aliyuncs.com/v2022MicroservicesTraces/"
        "CallGraph/CallGraph_0.tar.gz",
        {"trace": "traceid", "rpc": "rpc_id", "kind": "rpctype", "um": "um", "dm": "dm"}),
}
Edges = set[tuple[str, str]]


def checkout(name: str) -> Path:
    url, commit, _ = SOURCES[name]
    path = CACHE / name
    if not (path / ".git").exists():
        path.mkdir(parents=True, exist_ok=True)
        for command in (["init", "-q"], ["remote", "add", "origin", url]):
            subprocess.run(["git", "-C", str(path), *command], check=True)
    head = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "-q", "--verify", "HEAD"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    if head != commit:
        subprocess.run(["git", "-C", str(path), "fetch", "-q", "--depth", "1", "origin", commit],
                       check=True)
        subprocess.run(["git", "-C", str(path), "checkout", "-q", "FETCH_HEAD"], check=True)
    return path


def text(path: Path, pattern: str) -> str:
    return "\n".join(p.read_text(errors="ignore") for p in sorted(path.rglob(pattern)))


def online_boutique() -> tuple[str, Edges]:
    """Edges are the *_ADDR environment variables of each Deployment."""
    root = checkout("online-boutique")
    documents = list(yaml.safe_load_all((root / "release/kubernetes-manifests.yaml").read_text()))
    deployments = {d["metadata"]["name"]: d for d in documents if d and d["kind"] == "Deployment"}
    edges = set()
    for name, deployment in deployments.items():
        if name == "loadgenerator":
            continue
        for container in deployment["spec"]["template"]["spec"]["containers"]:
            for variable in container.get("env", []):
                host = str(variable.get("value", "")).split(":")[0]
                if variable["name"].endswith("_ADDR") and host in deployments:
                    edges.add((name, host))
    return "frontend", edges


def social_network() -> tuple[str, Edges]:
    """Edges are the config_json[...] lookups of each service and the nginx Lua clients."""
    root = checkout("deathstarbench") / "socialNetwork"
    edges = set()
    for directory in sorted((root / "src").iterdir()):
        if not directory.is_dir():
            continue
        name = re.sub(r"(?<!^)(?=[A-Z])", "-", directory.name).lower()
        for callee in re.findall(r'config_json\["([a-z-]+)"\]', text(directory, "*.cpp")):
            if callee not in (name, "secret"):
                edges.add((name, callee))
    lua = text(root / "nginx-web-server/lua-scripts", "*.lua")
    edges.update(("nginx-web-server", callee) for callee in re.findall(r'"([a-z-]+-service)"', lua))
    return "nginx-web-server", edges


def hotel_reservation() -> tuple[str, Edges]:
    """Edges are the srv-* names each service dials and the stores its main.go opens."""
    root = checkout("deathstarbench") / "hotelReservation"
    edges = set()
    for directory in sorted((root / "services").iterdir()):
        name = directory.name
        for callee in re.findall(r'"srv-([a-z]+)"', text(directory, "server.go")):
            if callee != name:
                edges.add((name, callee))
        main = (root / "cmd" / name / "main.go").read_text()
        if "MongoAddress" in main:
            edges.add((name, f"mongodb-{name}"))
        if "MemcAddress" in main:
            edges.add((name, f"memcached-{name}"))
    return "frontend", edges


def train_ticket() -> tuple[str, Edges]:
    """Edges are the ts-*-service names in the main Java sources of each service."""
    root = checkout("train-ticket")
    services = sorted(p.name for p in root.glob("ts-*-service") if (p / "src/main").is_dir())
    edges = set()
    for name in services:
        if name == "ts-gateway-service":
            continue
        source = text(root / name / "src/main", "*.java")
        for callee in re.findall(r"ts-[a-z0-9-]+-service", source):
            if callee != name and callee in services:
                edges.add((name, callee))
    return "", edges


def sock_shop() -> tuple[str, Edges]:
    """Each edge is backed by a pattern that must match the named source file."""
    evidence = [
        ("front-end", "catalogue", "front-end", "api/endpoints.js", r"http://catalogue%s"),
        ("front-end", "carts", "front-end", "api/endpoints.js", r"http://carts%s"),
        ("front-end", "orders", "front-end", "api/endpoints.js", r"http://orders%s"),
        ("front-end", "user", "front-end", "api/endpoints.js", r"http://user%s"),
        ("orders", "payment", "orders", "OrdersConfigurationProperties.java",
         r'Hostname\("payment"\)'),
        ("orders", "shipping", "orders", "OrdersConfigurationProperties.java",
         r'Hostname\("shipping"\)'),
        ("orders", "user", "orders", "OrdersController.java", r"item\.customer"),
        ("orders", "carts", "orders", "OrdersController.java", r"item\.items"),
        ("orders", "orders-db", "orders", "application.properties", r"\$\{db:orders-db\}"),
        ("carts", "carts-db", "carts", "application.properties", r"\$\{db:carts-db\}"),
        ("shipping", "rabbitmq", "shipping", "application.properties", r"rabbitmq\.host=rabbitmq"),
        ("catalogue", "catalogue-db", "catalogue", "main.go", r"tcp\(catalogue-db:3306\)"),
        ("user", "user-db", "user", "docker-compose.yml", r"MONGO_HOST=user-db"),
    ]
    edges = set()
    for caller, callee, repo, file, pattern in evidence:
        if not re.search(pattern, text(checkout(f"sock-shop-{repo}"), file)):
            raise SystemExit(f"sock-shop: no evidence for {caller} -> {callee} in {repo}/{file}")
        edges.add((caller, callee))
    return "front-end", edges


def reachable(entry: str, edges: Edges) -> tuple[list[str], list[tuple[str, str]]]:
    """Services reachable from entry and the edges among them, without back edges."""
    callees = defaultdict(list)
    for a, b in sorted(edges):
        callees[a].append(b)
    order: list[str] = []
    kept = []
    state: dict[str, int] = {}

    def visit(name: str) -> None:
        state[name] = 1
        order.append(name)
        for callee in callees[name]:
            if state.get(callee) == 1:
                continue
            kept.append((name, callee))
            if callee not in state:
                visit(callee)
        state[name] = 2

    sys.setrecursionlimit(10_000)
    visit(entry)
    return order, kept


def entries(edges: Edges, limit: int = 5, smallest: int = 5) -> list[str]:
    """Up to `limit` uncalled services with the largest reachable sets."""
    called = {b for _, b in edges}
    roots = sorted({a for a, _ in edges} - called)
    sized = [(len(reachable(root, edges)[0]), root) for root in roots]
    return [root for size, root in sorted(sized, key=lambda x: (-x[0], x[1])) if size >= smallest][
        :limit
    ]


def document(entry: str, edges: Edges, stores: set[str] | None = None) -> dict:
    names, kept = reachable(entry, edges)
    return {
        "entrypoint": entry,
        "components": [
            {"name": name, "kind": "store" if (
                name in stores if stores is not None else STORE.search(name)
            ) else "service"}
            for name in names
        ],
        "edges": [{"source": a, "target": b, "edge_type": "conjunctive"} for a, b in kept],
    }


def write(name: str, source: str, entry: str, edges: Edges) -> None:
    url, commit, licence = SOURCES[source]
    body = yaml.safe_dump(document(entry, edges), sort_keys=False)
    (OUT / f"{name}.yaml").write_text(
        f"# Call graph of {name}, read from {url}\n# at commit {commit} ({licence}).\n"
        f"# Regenerate with: python -m scripts.public_topologies\n{body}"
    )


def applications() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, source, extract in (
        ("online-boutique", "online-boutique", online_boutique),
        ("social-network", "deathstarbench", social_network),
        ("hotel-reservation", "deathstarbench", hotel_reservation),
        ("sock-shop", "sock-shop-front-end", sock_shop),
    ):
        entry, edges = extract()
        write(name, source, entry, edges)
    _, edges = train_ticket()
    for entry in entries(edges):
        write(f"train-ticket-{entry.removeprefix('ts-').removesuffix('-service')}",
              "train-ticket", entry, edges)


def alibaba(name: str, limit: int = 5, smallest: int = 5, largest: int = 60) -> None:
    """Union call graph of the most frequent entry services in the first call graph file."""
    url, column = ALIBABA[name]
    archive = CACHE / f"{name}.tar.gz"
    CACHE.mkdir(exist_ok=True)
    if not archive.exists():
        urllib.request.urlretrieve(url, archive)  # noqa: S310
    table = CACHE / f"{name}.csv"
    if not table.exists():
        with tarfile.open(archive) as tar:
            member = tar.getmembers()[0]
            source = tar.extractfile(member)
            assert source
            table.write_bytes(source.read())
    unknown = {"", "(?)", "UNKNOWN", "USER"}
    entry_of: dict[str, str] = {}
    with table.open(newline="") as rows:
        for row in csv.DictReader(rows):
            if row[column["rpc"]] == "0" and row[column["dm"]] not in unknown:
                entry_of[row[column["trace"]]] = row[column["dm"]]
    frequent = [entry for entry, _ in sorted(
        Counter(entry_of.values()).items(), key=lambda x: (-x[1], x[0]),
    )[:200]]
    graphs: dict[str, Edges] = {entry: set() for entry in frequent}
    stores: set[str] = set()
    with table.open(newline="") as rows:
        for row in csv.DictReader(rows):
            entry = entry_of.get(row[column["trace"]])
            a, b = row[column["um"]], row[column["dm"]]
            if entry in graphs and a not in unknown and b not in unknown and a != b:
                graphs[entry].add((a, b))
                if row[column["kind"]] in ("db", "mc", "mq"):
                    stores.add(b)
    target = CACHE / "public"
    target.mkdir(exist_ok=True)
    for old in target.glob(f"{name}-*.yaml"):
        old.unlink()
    kept = 0
    for entry in frequent:
        size = len(reachable(entry, graphs[entry])[0])
        if kept == limit or not smallest <= size <= largest:
            continue
        kept += 1
        doc = document(entry, graphs[entry], stores)
        alias = {c["name"]: f"ms-{i:02d}" for i, c in enumerate(doc["components"])}
        doc["entrypoint"] = alias[entry]
        for component in doc["components"]:
            component["name"] = alias[component["name"]]
        for edge in doc["edges"]:
            edge["source"], edge["target"] = alias[edge["source"]], alias[edge["target"]]
        (target / f"{name}-{kept}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))


if __name__ == "__main__":
    applications()
    if "--alibaba" in sys.argv:
        for trace in ALIBABA:
            alibaba(trace)
