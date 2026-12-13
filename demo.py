#!/usr/bin/env python3
"""Demo de principio a fin: una familia de Meta Ads hasta la asesoría agendada."""
import os, tempfile
os.environ.setdefault("ARI_DB", tempfile.mktemp(suffix=".db"))
import app

conn = app.db(); app.seed_demo_therapists(conn); conn.close()
guion = [
    "Hola, vi su anuncio. Soy María, mi hijo Tomás tiene 6 años, vivimos en Las Condes "
    "y le cuesta mucho comunicarse y adaptarse con sus pares en el colegio 😔",
    "¿Y cuánto cuesta?",          # Ari NO da precio de entrada
    "1",                          # elige el primer horario ofrecido
]
for msg in guion:
    print(f"\n👩 Familia: {msg}")
    r = app.handle_message("+56900000001", msg, source="meta_ads", campaign="ABC1-LasCondes")
    print(f"☀️ Ari: {r['reply']}\n⚙️ Acciones agénticas: {', '.join(r['actions'])}")

conn = app.db()
print("\n📊 Panel:", app.dashboard_data(conn)["metrics"])
for m in app.dashboard_data(conn)["matches"]:
    print(f"🤝 Matching propuesto (aprobación humana): {m['therapist']} · score {m['score']} · {m['reasons']}")
conn.close()
