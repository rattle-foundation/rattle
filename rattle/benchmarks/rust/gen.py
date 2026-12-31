#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Writes the input files of every program, the same bytes every time (fixed seeds)."""
import argparse, csv, math, os, random, struct

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("out", help="directory for the input files")
ap.add_argument("scale", nargs="?", type=float, default=1.0, help="multiply every size by this factor (default 1.0)")
args = ap.parse_args()
out, scale = args.out, args.scale
os.makedirs(out, exist_ok=True)
S = lambda n: max(1, int(n * scale))

def w(name, data):
    with open(os.path.join(out, name), "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)

r = random.Random(1)
w("sha256.in", r.randbytes(S(64 * 1024 * 1024)))
w("sieve.in", f"{S(200_000_000)}\n")
n = max(8, int(700 * scale ** (1 / 3)))
r = random.Random(2)
w("matmul.in", struct.pack("<Q", n) + b"".join(struct.pack("<d", r.uniform(-1, 1)) for _ in range(2 * n * n)))
w("nbody.in", f"{S(10_000_000)}\n")
r = random.Random(3)
w("sort.in", b"".join(struct.pack("<Q", r.getrandbits(64)) for _ in range(S(5_000_000))))
r = random.Random(4)
vocab = ["".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(r.randint(2, 10))) for _ in range(50_000)]
weights = [1 / (i + 1) for i in range(len(vocab))]
words = r.choices(vocab, weights, k=S(3_000_000))
lines, cur = [], []
for i, x in enumerate(words):
    cur.append(x)
    if len(cur) == 12:
        lines.append(" ".join(cur)); cur = []
w("wordcount.in", "\n".join(lines) + "\n")
w("binary_trees.in", f"{max(4, round(18 + math.log2(scale)))}\n")      # the work doubles with each level
r = random.Random(5)
w("numbers.in", "".join(f"{r.getrandbits(r.randint(1, 40))}\n" for _ in range(S(5_000_000))))

r = random.Random(6)
notes = ["", "shipped", "collect, after noon", 'label "fragile"', "desk 2\nwest entrance"]
with open(os.path.join(out, "csv_sales.in"), "w", encoding="ascii", newline="") as f:
    writer = csv.writer(f)
    for _ in range(S(1_000_000)):
        writer.writerow((r.randrange(8), r.choice(notes), r.randrange(1, 100_000)))

r = random.Random(7)
paths = ["/catalog", "/search", "/cart", "/checkout", "/static/app.js"]
with open(os.path.join(out, "lz77.in"), "wb") as f:
    for i in range(S(400_000)):
        line = f"{i} GET {r.choice(paths)} HTTP/1.1 {r.choice([200, 200, 304, 404])} {r.randrange(65536)}\n"
        f.write(line.encode("ascii"))

r = random.Random(8)
patterns = ["lib/{}/src/main.rs", "docs/{}/guide-07.md", "logs/{}/data/2025-12.csv", "images/{}.png",
            "lib/{}/src/main.rst", "docs/{}/guide-109.md", "logs/{}/data/1999-12.csv", "cache/{}.tmp"]
with open(os.path.join(out, "glob_match.in"), "wb") as f:
    for i in range(S(600_000)):
        f.write((r.choice(patterns).format(i) + "\n").encode("ascii"))

r = random.Random(9)
with open(os.path.join(out, "par_sort.in"), "wb") as f:
    for _ in range(S(4_000_000)):
        f.write(struct.pack("<Q", 1_700_000_000_000 + r.randrange(86_400_000)))

r = random.Random(10)
with open(os.path.join(out, "json_query.in"), "wb") as f:
    for i in range(S(120_000)):
        items = []
        for j in range(4):
            size = f'"bytes":{r.randrange(1 << 32)}'
            state = '"state":"complete"' if r.randrange(3) else '"state":"pending"'
            items.append("{" + (size + "," + state if j % 2 else state + "," + size) + "}")
        reply = '{"label":"batch \\"%d\\"","data":{"downloads":[%s]}}\n' % (i, ",".join(items))
        f.write(reply.encode("ascii"))

r = random.Random(11)
with open(os.path.join(out, "http_headers.in"), "wb") as f:
    for i in range(S(400_000)):
        method = r.choice(["GET", "HEAD", "OPTIONS"])
        host = r.choice(["api", "static", "www", "shop"]) + ".example"
        field = "Host: " + host if i % 2 else "hOsT:\t" + host.upper() + " "
        headers = [field, "Accept: */*", "User-Agent: client/1"]
        r.shuffle(headers)
        request = f"{method} /items/{i} HTTP/1.1\r\n" + "\r\n".join(headers) + "\r\n\r\n"
        f.write(request.encode("ascii"))

r = random.Random(12)
with open(os.path.join(out, "ini_merge.in"), "wb") as f:
    for keys in (range(32), range(0, 33, 2)):
        f.write(b"; configuration layer\n")
        for i in range(S(4_000)):
            f.write(f"\n[service{i}]\n".encode("ascii"))
            for k in keys:
                f.write(f"limit{k} = {r.randrange(10000)}\n".encode("ascii"))

r = random.Random(13)
with open(os.path.join(out, "formula.in"), "wb") as f:
    for _ in range(S(250_000)):
        k = r.randrange(1, 10)
        expr = r.choice([f"AB+{k}*C-", f"A{k}B+*C+", f"BC*A{k}+-", f"CAB-*{k}+"])
        f.write((expr + "\n").encode("ascii"))

r = random.Random(14)
with open(os.path.join(out, "huffman.in"), "wb") as f:
    f.write(bytes(r.choices(range(16), weights=[256 // (i + 1) for i in range(16)], k=S(2_000_000))))

r = random.Random(15)
with open(os.path.join(out, "delta_rle.in"), "wb") as f:
    remaining = S(3_000_000)
    reading = 100_000
    while remaining:
        step = r.randrange(8)
        length = min(remaining, r.choice([1, 2, 5, 20, 60, 360]))
        for _ in range(length):
            reading += step
            f.write(struct.pack("<I", reading))
        remaining -= length

r = random.Random(16)
with open(os.path.join(out, "invoice_sort.in"), "wb") as f:
    for _ in range(S(500_000)):
        f.write(struct.pack("<III", r.randrange(2000), r.randrange(90), r.randrange(1, 500_001)))

r = random.Random(17)
with open(os.path.join(out, "radix_sort.in"), "wb") as f:
    for _ in range(S(2_000_000)):
        subnet = r.randrange(256)
        f.write(bytes([subnet, subnet ^ 85, subnet ^ 170, r.randrange(256)]))

r = random.Random(18)
with open(os.path.join(out, "merge_logs.in"), "wb") as f:
    for service in range(8):
        stamp = 0
        for _ in range(S(50_000)):
            stamp += r.randrange(10)
            f.write(f"{service} {stamp} {r.randrange(100_000)}\n".encode("ascii"))

r = random.Random(19)
with open(os.path.join(out, "lru_cache.in"), "wb") as f:
    for i in range(S(3_000_000)):
        base = (i // 100_000) * 1024
        page = (base + r.randrange(2048)) % 65536 if r.randrange(5) else r.randrange(65536)
        f.write(struct.pack("<H", page))

r = random.Random(20)
n = max(2, S(80_000))
with open(os.path.join(out, "routes.in"), "wb") as f:
    f.write(f"{n}\n".encode("ascii"))
    for i in range(n):
        for step in [1, r.randrange(1, n), r.randrange(1, n), r.randrange(1, n)]:
            f.write(f"{i} {(i + step) % n} {r.randrange(1, 61)}\n".encode("ascii"))

r = random.Random(21)
with open(os.path.join(out, "inverted_index.in"), "wb") as f:
    for _ in range(S(60_000)):
        terms = [r.randrange(1024) for _ in range(23)]
        terms.append(terms[0])
        f.write((" ".join(map(str, terms)) + "\n").encode("ascii"))
    f.write(b"\n")
    for _ in range(S(1_000)):
        f.write(f"{r.randrange(1024)} {r.randrange(1024)}\n".encode("ascii"))

r = random.Random(22)
with open(os.path.join(out, "line_diff.in"), "wb") as f:
    n = S(3_200)
    for i in range(n):
        f.write(f"check_{i}();\n".encode("ascii"))
    f.write(b"\n")
    for i in range(n):
        if i == 0 or r.randrange(12) == 0:
            f.write(f"test_{i}();\n".encode("ascii"))
        if i != 0 and r.randrange(10):
            f.write(f"check_{i}();\n".encode("ascii"))

r = random.Random(23)
tokens = ["café", "cafe\u0301", "東京", "Ελλάδα", "दुनिया", "العالم", "редактор", "text"]
spaces = [" ", "\t", "\r\n", "\u00a0", "\u2003", "\u3000", "  "]
with open(os.path.join(out, "utf8_words.in"), "wb") as f:
    for _ in range(S(1_000_000)):
        f.write((r.choice(tokens) + r.choice(spaces)).encode("utf-8"))

r = random.Random(24)
n = max(4, round(480 * scale ** (1 / 3)))
matrix = [[0] * n for _ in range(n)]
for i in range(n):
    for j in range(i):
        matrix[i][j] = matrix[j][i] = -r.randrange(1, 10)
currents = [1 + (i * 37) % 101 for i in range(n)]
with open(os.path.join(out, "lu_solve.in"), "wb") as f:
    f.write(struct.pack("<Q", n))
    for i, row in enumerate(matrix):
        row[i] = 100 - sum(row)  # One private resistor per mesh.
        f.write(struct.pack(f"<{n}d", *row))
    for row in matrix:
        f.write(struct.pack("<d", sum(a * x for a, x in zip(row, currents))))

r = random.Random(25)
width = max(32, round(2400 * math.sqrt(scale)))
height = max(40, round(3200 * math.sqrt(scale)))
with open(os.path.join(out, "sobel.in"), "wb") as f:
    f.write(struct.pack("<II", width, height))
    for y in range(height):
        row = bytearray(r.randbytes(width))
        for x in range(width):
            page = width // 10 <= x < width * 9 // 10 and height // 10 <= y < height * 9 // 10
            ink = width // 5 <= x < width * 4 // 5 and height // 5 <= y < height * 4 // 5 and y % 24 < 4
            row[x] = (220 if page and not ink else 20) + (row[x] & 15)
        f.write(row)

r = random.Random(26)
with open(os.path.join(out, "fft.in"), "wb") as f:
    for i in range(512):
        angle = -2 * math.pi * i / 1024
        f.write(struct.pack("<dd", math.cos(angle), math.sin(angle)))
    for _ in range(S(512)):
        k = r.randrange(10, 251)
        samples = []
        for i in range(1024):
            phase = 2 * math.pi * k * i / 1024
            samples.append(round(12000 * math.sin(phase) + 4000 * math.sin(2 * phase)))
        f.write(struct.pack("<1024h", *samples))

r = random.Random(27)
alphabet = "abcdefghijklmnopqrstuvwxy"
dictionary = ["".join(r.choices(alphabet, k=r.randrange(5, 11))) for _ in range(S(80_000))]
with open(os.path.join(out, "prefix_trie.in"), "wb") as f:
    for word in dictionary:
        f.write((word + "\n").encode("ascii"))
    f.write(b"\n")
    for i in range(S(30_000)):
        word = r.choice(dictionary)
        if i % 5 == 0:
            word = word[:-1] + "z"
        for end in range(1, len(word) + 1):
            f.write((word[:end] + "\n").encode("ascii"))
