# ============================================================
#   Bot Discord : DiscordLink
#   Auteur      : ArtiXX
#   Version     : 1.1
#
#   Déploiement sur Railway.app :
#     1. Crée un repo GitHub avec ce fichier + requirements.txt
#     2. Connecte Railway à ton GitHub
#     3. Dans Railway > Variables, ajoute les variables ci-dessous
#     4. Railway build et lance automatiquement
#
#   Variables d'environnement à définir sur Railway :
#     BOT_TOKEN    → Token de ton bot Discord
#     GUILD_ID     → ID de ton serveur Discord
#     ROLE_LINKED  → Nom du rôle à donner (ex: "Lié Nova Life")
#     API_SECRET   → Mot de passe secret partagé avec le plugin C#
#                    (protège l'API HTTP contre les accès non autorisés)
# ============================================================

import os
import discord
from discord import app_commands
from discord.ext import commands
import aiohttp
import threading
import time
from flask import Flask, request, jsonify

# ============================================================
# ⚙️ Configuration via variables d'environnement (JAMAIS en dur !)
# ============================================================
BOT_TOKEN   = os.environ.get("BOT_TOKEN",   "MANQUANT")
GUILD_ID    = int(os.environ.get("GUILD_ID", "0"))
ROLE_LINKED = os.environ.get("ROLE_LINKED", "Lié Nova Life")
API_SECRET  = os.environ.get("API_SECRET",  "changez_moi")
API_PORT    = int(os.environ.get("PORT",     "7772"))  # Railway injecte PORT automatiquement

# ============================================================
# Stockage en mémoire des codes
# { "123456": { "charId": 42, "fullName": "Jean DUPONT", "expires": 1700000000.0 } }
# ============================================================
pending_codes: dict = {}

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
    print(f"✅ Bot connecté : {bot.user} | Serveur : {GUILD_ID}")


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

    # Validation du format
    if not code.isdigit() or len(code) != 6:
        await interaction.followup.send(
            "❌ Le code doit être un nombre à **6 chiffres**.\n"
            "Utilise `/discord` en jeu pour obtenir ton code.",
            ephemeral=True
        )
        return

    # ── Vérification du code dans le dictionnaire local ─────
    if code not in pending_codes:
        await interaction.followup.send(
            "❌ Code invalide ou déjà utilisé.\n"
            "Génère un nouveau code avec `/discord` en jeu.",
            ephemeral=True
        )
        return

    entry = pending_codes[code]

    if time.time() > entry["expires"]:
        del pending_codes[code]
        await interaction.followup.send(
            "❌ Ce code a **expiré**.\n"
            "Génère-en un nouveau avec `/discord` en jeu.",
            ephemeral=True
        )
        return

    full_name = entry["fullName"]
    del pending_codes[code]  # Usage unique

    # ── Récupération du membre Discord ───────────────────────
    guild  = bot.get_guild(GUILD_ID)
    member = guild.get_member(interaction.user.id)

    if member is None:
        await interaction.followup.send(
            "❌ Impossible de trouver ton profil dans ce serveur.",
            ephemeral=True
        )
        return

    # ── Renommer le membre avec son identité Nova Life ───────
    rename_ok = True
    try:
        await member.edit(nick=full_name)
    except discord.Forbidden:
        rename_ok = False

    # ── Attribuer le rôle ────────────────────────────────────
    role = discord.utils.get(guild.roles, name=ROLE_LINKED)
    if role:
        try:
            await member.add_roles(role)
        except discord.Forbidden:
            pass

    # ── Message de confirmation ──────────────────────────────
    embed = discord.Embed(
        title="✅ Compte lié avec succès !",
        description=(
            f"Ton compte Discord est maintenant lié au personnage\n"
            f"**{full_name}** sur Nova Life.\n\n"
            + ("" if rename_ok else
               f"⚠️ Je n'ai pas pu te renommer en **{full_name}**.\n"
               "Demande à un admin de le faire manuellement.\n\n")
        ),
        color=0x57F287
    )
    embed.set_footer(text="By ArtiXX • Nova Life")
    await interaction.followup.send(embed=embed, ephemeral=True)

    print(f"[DiscordLink] {interaction.user} lié à {full_name}")


# ============================================================
# API HTTP Flask — reçoit les codes depuis le plugin Nova Life
#
# Sécurité : chaque requête doit porter le header
#   X-API-Secret: <API_SECRET>
#   → Même valeur que la variable d'env API_SECRET
# ============================================================
flask_app = Flask(__name__)


def check_secret(req):
    """Vérifie le secret partagé dans le header de la requête."""
    return req.headers.get("X-Api-Secret") == API_SECRET


@flask_app.route("/register", methods=["POST"])
def register_code():
    """
    Enregistre un nouveau code envoyé par le plugin Nova Life.
    Header requis : X-Api-Secret: <API_SECRET>
    Body JSON     : { "code": "123456", "charId": 42, "fullName": "Jean DUPONT" }
    """
    if not check_secret(request):
        return jsonify({"success": False, "error": "Non autorisé."}), 401

    data      = request.get_json(silent=True) or {}
    code      = str(data.get("code", "")).strip()
    char_id   = data.get("charId")
    full_name = data.get("fullName", "")

    if not code or not char_id or not full_name:
        return jsonify({"success": False, "error": "Données manquantes."}), 400

    # Supprimer l'éventuel ancien code du même joueur
    to_remove = [k for k, v in pending_codes.items() if v["charId"] == char_id]
    for k in to_remove:
        del pending_codes[k]

    pending_codes[code] = {
        "charId":   char_id,
        "fullName": full_name,
        "expires":  time.time() + 10 * 60  # 10 minutes
    }
    print(f"[API] Code enregistré : {code} → {full_name}")
    return jsonify({"success": True})


@flask_app.route("/health", methods=["GET"])
def health():
    """Endpoint de santé — Railway l'utilise pour vérifier que le bot tourne."""
    return jsonify({"status": "ok", "bot": str(bot.user)}), 200


def run_flask():
    flask_app.run(host="0.0.0.0", port=API_PORT, debug=False, use_reloader=False)


# ============================================================
# Point d'entrée
# ============================================================
if __name__ == "__main__":
    if BOT_TOKEN == "MANQUANT":
        print("❌ BOT_TOKEN non défini ! Ajoute-le dans les variables Railway.")
        exit(1)

    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    print(f"🌐 API HTTP démarrée sur le port {API_PORT}")

    bot.run(BOT_TOKEN)
