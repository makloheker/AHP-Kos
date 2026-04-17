from flask import Flask, render_template, request, redirect, url_for
from db import get_db
import math

app = Flask(__name__)

# Labels
CRIT = ["Lokasi","Biaya","Fasilitas"]
LOK = ["< 1 KM","1-2 KM","> 2 KM"]
BIO = ["< 500 ribu","500 ribu-1 jt","> 1 jt"]
FAS = ["Sangat lengkap","Lengkap","Kurang lengkap"]

def saaty_weights(matrix):
    # geometric mean approximation
    n = len(matrix)
    gm = [1.0]*n
    for i in range(n):
        prod = 1.0
        for j in range(n):
            prod *= matrix[i][j]
        gm[i] = prod ** (1.0/n)
    s = sum(gm)
    w = [g/s for g in gm]
    # lambda max and CR
    # (M·w)/w averaged
    mw = []
    for i in range(n):
        srow = 0.0
        for j in range(n):
            srow += matrix[i][j]*w[j]
        mw.append(srow)
    ratios = [mw[i]/w[i] for i in range(n)]
    lam = sum(ratios)/n
    CI = (lam - n)/(n-1) if n > 1 else 0.0
    RI = {1:0.0,2:0.0,3:0.58,4:0.90,5:1.12}.get(n,1.12)
    CR = (CI/RI) if RI>0 else 0.0
    return w, CR

def fetch_pairs_map():
    conn = get_db(); cur = conn.cursor(dictionary=True)
    cur.execute("SELECT kind,a,b,value FROM pairwise")
    rows = cur.fetchall(); cur.close(); conn.close()
    mp = {}
    for r in rows:
        mp[(r["kind"], r["a"], r["b"])] = float(r["value"])
    return mp

def build_matrix(labels, kind, pairs_map):
    n = len(labels)
    M = [[1.0]*n for _ in range(n)]
    index = {lab:i for i,lab in enumerate(labels)}
    for (k,a,b),v in pairs_map.items():
        if k != kind: continue
        if a not in index or b not in index: continue
        i = index[a]; j = index[b]
        M[i][j] = float(v)
        M[j][i] = 1.0/float(v)
    return M

def analyze_matrix(labels, kind, pairs_map):
    n = len(labels)
    M = build_matrix(labels, kind, pairs_map)   # <-- FIX: kind, bukan type
    w, cr = saaty_weights(M)

    # geometric mean
    gm = []
    for i in range(n):
        prod = 1.0
        for v in M[i]:
            prod *= v
        gm.append(prod ** (1.0/n))

    s = sum(gm)
    norm = [g/s for g in gm]

    return {"labels": labels, "matrix": M, "geom": gm, "norm": norm, "weights": w, "cr": cr}

def parse_ratio(text, default):
    if text is None or text.strip() == "":
        return float(default)
    t = text.strip()
    if "/" in t:
        num, den = t.split("/", 1)
        return float(num.strip()) / float(den.strip())
    return float(t)


def current_weights_and_cr():
    pairs = fetch_pairs_map()
    Mk = build_matrix(CRIT, "kriteria", pairs)
    Ml = build_matrix(LOK, "lokasi", pairs)
    Mb = build_matrix(BIO, "biaya", pairs)
    Mf = build_matrix(FAS, "fasilitas", pairs)
    wk, crk = saaty_weights(Mk)
    wl, crl = saaty_weights(Ml)
    wb, crb = saaty_weights(Mb)
    wf, crf = saaty_weights(Mf)
    return {
        "kriteria": wk, "lokasi": wl, "biaya": wb, "fasilitas": wf
    }, {"kriteria":crk,"lokasi":crl,"biaya":crb,"fasilitas":crf}, pairs

def set_pair(kind,a,b,val):
    conn = get_db(); cur = conn.cursor()
    # upsert
    cur.execute("UPDATE pairwise SET value=%s WHERE kind=%s AND a=%s AND b=%s", (val,kind,a,b))
    if cur.rowcount == 0:
        cur.execute("INSERT INTO pairwise(kind,a,b,value) VALUES(%s,%s,%s,%s)", (kind,a,b,val))
    conn.commit(); cur.close(); conn.close()

def add_alternatif_row(nama,lok,biaya,fasil):
    conn = get_db(); cur = conn.cursor()
    cur.execute("INSERT INTO alternatif(nama,lokasi_kat,biaya_kat,fasilitas_kat) VALUES(%s,%s,%s, %s)",
                (nama,lok,biaya,fasil))
    conn.commit(); cur.close(); conn.close()

def delete_alternatif_row(id_):
    conn = get_db(); cur = conn.cursor()
    cur.execute("DELETE FROM alternatif WHERE id=%s", (id_,))
    conn.commit(); cur.close(); conn.close()

def fetch_alternatif_with_scores(weights):
    conn = get_db(); cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM alternatif ORDER BY id DESC")
    rows = cur.fetchall()
    cur.close(); conn.close()

    # Map sub weights
    map_l = {LOK[i]:weights["lokasi"][i] for i in range(3)}
    map_b = {BIO[i]:weights["biaya"][i] for i in range(3)}
    map_f = {FAS[i]:weights["fasilitas"][i] for i in range(3)}
    wk = weights["kriteria"]

    for r in rows:
        s_loc = map_l[r["lokasi_kat"]]
        s_bio = map_b[r["biaya_kat"]]
        s_fas = map_f[r["fasilitas_kat"]]
        total = wk[0]*s_loc + wk[1]*s_bio + wk[2]*s_fas
        r["skor_total"] = total

    # Ranking
    sorted_totals = sorted([r["skor_total"] for r in rows], reverse=True)
    for r in rows:
        r["rank"] = sorted_totals.index(r["skor_total"]) + 1
    return rows

@app.route("/")
def home():
    weights, crs, _ = current_weights_and_cr()
    rows = fetch_alternatif_with_scores(weights)
    return render_template("home.html", rows=rows, weights=weights, msg=request.args.get("msg"), ok=True)

@app.route("/add", methods=["POST"])
def add_alternatif():
    nama = request.form.get("nama","").strip()
    lokasi = request.form.get("lokasi")
    biaya = request.form.get("biaya")
    fasilitas = request.form.get("fasilitas")
    if not nama:
        return redirect(url_for('home', msg="Nama wajib diisi"))
    add_alternatif_row(nama,lokasi,biaya,fasilitas)
    return redirect(url_for('home', msg="Alternatif ditambahkan"))

@app.route("/delete", methods=["POST"])
def delete_alternatif():
    id_ = request.form.get("id")
    delete_alternatif_row(id_)
    return redirect(url_for('home', msg="Alternatif dihapus"))



@app.route("/admin", methods=["GET","POST"])
def admin():
    weights, crs, pairs = current_weights_and_cr()
    msg = None; ok=True
    if request.method == "POST":
        try:
            gv = lambda name, default: parse_ratio(request.form.get(name), default)

            # Kriteria (nama EXACT)
            set_pair("kriteria","Lokasi","Biaya",      gv("k_Lokasi_Biaya",      3))
            set_pair("kriteria","Lokasi","Fasilitas",  gv("k_Lokasi_Fasilitas",  5))
            set_pair("kriteria","Biaya","Fasilitas",   gv("k_Biaya_Fasilitas",   3))

            # Lokasi 
            set_pair("lokasi","< 1 KM","1-2 KM",       gv("l_< 1 KM_1-2 KM",     3))
            set_pair("lokasi","< 1 KM","> 2 KM",       gv("l_< 1 KM_> 2 KM",     7))
            set_pair("lokasi","1-2 KM","> 2 KM",       gv("l_1-2 KM_> 2 KM",     5))

            # Biaya 
            set_pair("biaya","< 500 ribu","500 ribu-1 jt", gv("b_< 500 ribu_500 ribu-1 jt", 5))
            set_pair("biaya","< 500 ribu","> 1 jt",        gv("b_< 500 ribu_> 1 jt",       9))
            set_pair("biaya","500 ribu-1 jt","> 1 jt",     gv("b_500 ribu-1 jt_> 1 jt",    5))

            # Fasilitas
            set_pair("fasilitas","Sangat lengkap","Lengkap",         gv("f_Sangat lengkap_Lengkap",       3))
            set_pair("fasilitas","Sangat lengkap","Kurang lengkap",  gv("f_Sangat lengkap_Kurang lengkap",7))
            set_pair("fasilitas","Lengkap","Kurang lengkap",         gv("f_Lengkap_Kurang lengkap",       5))

            msg = "Bobot diperbarui."
        except Exception as e:
            msg = f"Gagal menyimpan: {e}"; ok=False

        weights, crs, pairs = current_weights_and_cr()

    analysis = {
        "kriteria":  analyze_matrix(CRIT, "kriteria",  pairs),
        "lokasi":    analyze_matrix(LOK,  "lokasi",    pairs),
        "biaya":     analyze_matrix(BIO,  "biaya",     pairs),
        "fasilitas": analyze_matrix(FAS,  "fasilitas", pairs),
    }
    return render_template("admin.html", weights=weights, crs=crs, pairs=pairs, msg=msg, ok=ok, analysis=analysis)


if __name__ == "__main__":
    app.run(debug=True)
