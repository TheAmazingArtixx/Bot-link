# ============================================================
#   Bot Discord : DiscordLink
#   Auteur      : ArtiXX
#   Description : Commande /link <code> pour lier son compte
#                 Discord à son personnage Nova Life.
#                 Le bot renomme l'utilisateur avec
#                 "Prénom NOM" automatiquement.
#
#   Dépendances :
#       pip install discord.py aiohttp flask
#
#   Hébergement GRATUIT recommandé :
#       → Railway.app  (https://railway.app)       ← Le plus simple, 5$/mois offert
#       → Render.com   (https://render.com)        ← Gratuit avec sleep automatique
#       → Fl0.com      (https://fl0.com)           ← Gratuit, très simple
#       → Replit.com   (https://replit.com)        ← Gratuit, idéal pour débuter
#
#   Lancer le bot :
#       python bot.py
# ============================================================

import discord
from discord import app_commands
from discord.ext import commands
import aiohttp
import asyncio
import threading
from flask import Flask, request, jsonify
import os

# ============================================================
# ⚙️  CONFIGURATION — modifie ces valeurs avant de lancer !
# ============================================================

BOT_TOKEN   = "MTQ4MDMyODg3OTM4NTIxNTA4Nw.G7Stmt.dz9EfUCdyRqo2VQ94C9cdEZHWdWZ1dGlAC1h6Y"          # Token du bot Discord
GUILD_ID    = 1480326517220180030            # ID de ton serveur Discord
ROLE_LINKED = "Citoyen"              # Nom du rôle à attribuer après liaison (crée-le sur Discord)
API_PORT    = 5000                          # Port de l'API HTTP locale (doit correspondre au plugin C#)

# ============================================================
# Stockage en mémoire des codes valides
# { "code": { "charId": int, "fullName": str, "expires": float } }
# Ce dictionnaire est alimenté par l'API HTTP reçue depuis le serveur Nova Life
# ============================================================
pending_codes: dict[str, dict] = {}

# ============================================================
# Bot Discord
# ============================================================
intents = discord.Intents.default()
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree


@bot.event
async def on_ready():
    await tree.sync(guild=discord.Object(id=GUILD_ID))
    print(f"✅ Bot connecté en tant que {bot.user} — Commandes synchronisées sur le serveur {GUILD_ID}")


# ============================================================
# Commande slash /link <code>
# ============================================================
@tree.command(
    name="link",
    description="Liez votre compte Discord à votre personnage Nova Life",
    guild=discord.Object(id=GUILD_ID)
)
@app_commands.describe(code="Le code à 6 chiffres affiché en jeu avec /discord")
async def link(interaction: discord.Interaction, code: str):
    await interaction.response.defer(ephemeral=True)

    code = code.strip()

    # Vérification du format
    if not code.isdigit() or len(code) != 6:
        await interaction.followup.send(
            "❌ Le code doit être un nombre à **6 chiffres**.\n"
            "Utilise `/discord` en jeu pour obtenir ton code.",
            ephemeral=True
        )
        return

    # Vérification via l'API HTTP du plugin Nova Life
    async with aiohttp.ClientSession() as session:
        try:
            async with session.post(
                f"http://127.0.0.1:{API_PORT}/validate",
                json={"code": code},
                timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                data = await resp.json()
        except Exception as e:
            await interaction.followup.send(
                "❌ Impossible de contacter le serveur Nova Life. Est-il en ligne ?\n"
                f"`{e}`",
                ephemeral=True
            )
            return

    if not data.get("success"):
        await interaction.followup.send(
            f"❌ {data.get('error', 'Code invalide ou expiré.')}\n"
            "Génère un nouveau code avec `/discord` en jeu.",
            ephemeral=True
        )
        return

    full_name = data["fullName"]  # ex: "Jean DUPONT"
    guild = bot.get_guild(GUILD_ID)
    member = guild.get_member(interaction.user.id)

    if member is None:
        await interaction.followup.send("❌ Impossible de trouver ton profil dans ce serveur.", ephemeral=True)
        return

    # ── Renommer le membre avec son identité Nova Life ──────
    try:
        await member.edit(nick=full_name)
    except discord.Forbidden:
        await interaction.followup.send(
            f"⚠️ Je n'ai pas pu te renommer en **{full_name}** (permissions insuffisantes).\n"
            "Demande à un admin de le faire manuellement.",
            ephemeral=True
        )

    # ── Attribuer le rôle "Lié Nova Life" ───────────────────
    role = discord.utils.get(guild.roles, name=ROLE_LINKED)
    if role:
        try:
            await member.add_roles(role)
        except discord.Forbidden:
            pass  # On continue même si le rôle échoue

    # ── Message de confirmation ──────────────────────────────
    embed = discord.Embed(
        title="✅ Compte lié avec succès !",
        description=(
            f"Ton compte Discord est maintenant lié au personnage\n"
            f"**{full_name}** sur Nova Life.\n\n"
            f"Ton pseudo a été mis à jour sur ce serveur."
        ),
        color=0x57F287
    )
    embed.set_footer(text="By ArtiXX • Nova Life")
    await interaction.followup.send(embed=embed, ephemeral=True)

    print(f"[DiscordLink] {interaction.user} lié à {full_name}")


# ============================================================
# Micro API HTTP Flask — reçoit les codes du plugin C#
# Écoute sur le même port que API_PORT dans DiscordLink.cs
#
# Endpoint POST /validate
#   Body JSON : { "code": "123456" }
#   Réponse   : { "success": true,  "fullName": "Jean DUPONT" }
#               { "success": false, "error": "..." }
#
# Note : sur Railway / Render, cette API est accessible
#        depuis le serveur Nova Life via son IP publique.
# ============================================================
flask_app = Flask(__name__)

@flask_app.route("/validate", methods=["POST"])
def validate_code():
    data = request.get_json()
    code = str(data.get("code", "")).strip()

    import time

    if code not in pending_codes:
        return jsonify({"success": False, "error": "Code invalide ou déjà utilisé."})

    entry = pending_codes[code]

    if time.time() > entry["expires"]:
        del pending_codes[code]
        return jsonify({"success": False, "error": "Ce code a expiré. Génère-en un nouveau avec /discord en jeu."})

    full_name = entry["fullName"]
    del pending_codes[code]  # Usage unique
    return jsonify({"success": True, "fullName": full_name})


@flask_app.route("/register", methods=["POST"])
def register_code():
    """
    Endpoint appelé par le plugin Nova Life pour enregistrer un nouveau code.
    Body JSON : { "code": "123456", "charId": 42, "fullName": "Jean DUPONT" }
    """
    import time
    data = request.get_json()
    code     = str(data.get("code", "")).strip()
    char_id  = data.get("charId")
    full_name = data.get("fullName", "")

    if not code or not char_id or not full_name:
        return jsonify({"success": False, "error": "Données manquantes."}), 400

    # Supprimer un éventuel ancien code du même joueur
    to_remove = [k for k, v in pending_codes.items() if v["charId"] == char_id]
    for k in to_remove:
        del pending_codes[k]

    pending_codes[code] = {
        "charId":   char_id,
        "fullName": full_name,
        "expires":  time.time() + 10 * 60  # 10 minutes
    }
    return jsonify({"success": True})


def run_flask():
    flask_app.run(host="0.0.0.0", port=API_PORT, debug=False, use_reloader=False)


# ============================================================
# Point d'entrée
# ============================================================
if __name__ == "__main__":
    # Lance Flask dans un thread séparé
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    print(f"🌐 API HTTP démarrée sur le port {API_PORT}")

    # Lance le bot Discord
    bot.run(BOT_TOKEN)
