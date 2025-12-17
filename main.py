
import asyncio
import yt_dlp
import time
import re
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, InputMediaPhoto, InputMediaDocument, InputMediaVideo, WebAppInfo, MenuButtonWebApp
from config import API_ID, API_HASH, BOT_TOKEN, DATA_DIR, COOKIE_MAP, DATABASE_CHANNEL, BASE_DIR, OWNER_ID
from database import get_config, url_storage, hashtag_db, can_download, cancel_all, add_active, remove_active
from utils import format_bytes, limpiar_url, sel_cookie, resolver_url_facebook, descargar_galeria, scan_channel_history
import shutil
import os # Asegurar os
from io import BytesIO
import aiohttp # Para descargar cover manual
# Extractor JAV (Requests + Base64)
from jav_extractor import extraer_jav_directo
# Sniffer Manual (Playwright - Solo si se activa botón)
# from sniffer import detectar_video_real # Eliminado 
from downloader import procesar_descarga
from manga_service import get_manga_metadata, process_manga_download, get_manga_chapters, get_all_mangas_paginated
from firebase_service import save_bot_config
# Firebase Imports
from firebase_service import get_cached_file, save_cached_file, get_cached_data, register_user

print("🚀 Iniciando Bot Pro (JAV Turbo + FB Fix + Auto-Swap)...")

SESSION_PATH = os.path.join(DATA_DIR, "mi_bot_pro")
app = Client(SESSION_PATH, api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN, workers=100)
BOT_USERNAME = None
print(f"🍪 Checking cookies dir: {os.listdir(os.path.join(DATA_DIR, '../cookies')) if os.path.exists(os.path.join(DATA_DIR, '../cookies')) else 'Missing cookies dir'}")

async def pre_resolve_channel():
    if DATABASE_CHANNEL:
        try:
            print(f"🔍 Verifying access to Backup Channel: {DATABASE_CHANNEL}")
            chat = await app.get_chat(DATABASE_CHANNEL)
            print(f"✅ Backup Channel Found: {chat.title} ({chat.id})")
        except Exception as e:
            print(f"❌ Error accessing Backup Channel: {e}")
            print("⚠️ Make sure the bot is an ADMIN in the channel.")

# Hook startup removed (Manual call in start_bot)

# --- MENÚ PRINCIPAL ---
def gen_kb(conf, user_id=None):
    # --- MODO PARTY (Exclusivo) ---
    if conf.get('party_mode'):
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 Atrás (Salir Modo Party)", callback_data="menu|party_off")]
        ])

    c_html = "🟢" if conf.get('html_mode') else "🔴"
    c_meta = "🟢" if conf.get('meta') else "🔴"
    lang_flag = "🇪🇸" if conf.get('lang', 'es') == 'es' else "🇺🇸"
    
    q_auto_val = conf.get('q_auto')
    txt_auto = "Desact."
    if q_auto_val == 'max': txt_auto = "Máx"
    elif q_auto_val == 'min': txt_auto = "Mín"
    
    fmt_val = conf.get('fmt', 'mp4')
    fmt_icon = "🎵 MP3" if fmt_val == 'mp3' else "📹 MP4"
    
    # Fast Mode (Liberado)
    aria_icon = "🟢" if conf.get('fast_enabled', True) else "🔴"
    cb_fast = "toggle|fast"

    doc_icon = "🟢" if conf.get('doc_mode', False) else "🔴"
    group_icon = "🟢" if conf.get('group_mode', True) else "🔴"

    kb = []
    kb.extend([
        [InlineKeyboardButton(f"⚙️ Auto: {txt_auto}", callback_data="menu|auto")],
        [InlineKeyboardButton(f"🌐 Idioma: {lang_flag}", callback_data="toggle|lang")],
        
        [InlineKeyboardButton(f"📦 Formato: {fmt_icon}", callback_data="toggle|fmt")],
        [InlineKeyboardButton(f"🚀 Fast: {aria_icon}", callback_data=cb_fast)],
        [InlineKeyboardButton(f"📝 Metadatos: {c_meta}", callback_data="toggle|meta"),
         InlineKeyboardButton(f"📄 Doc: {doc_icon}", callback_data="toggle|doc")],
         
        [InlineKeyboardButton(f"👥 Agrupar: {group_icon}", callback_data="toggle|group")],
         
        [InlineKeyboardButton("🎉 Modo Party", callback_data="menu|party_on"),
         InlineKeyboardButton("🌀 Manga Flow", callback_data="menu|mflow")]
    ])
    
    # 3. ADMIN PANEL BUTTON (Solo Owner)
    if user_id == OWNER_ID:
        kb.append([InlineKeyboardButton("👮‍♂️ Panel Admin (Stats)", callback_data="menu|admin")])

    return InlineKeyboardMarkup(kb)

@app.on_callback_query()
async def cb(c, q):
    data = q.data
    msg = q.message
    cid = msg.chat.id
    conf = get_config(cid)

    # --- UI DEBOUNCE / ANTI-SPAM CLIC ---
    # Evita doble ejecución si el usuario clica rápido
    uid = q.from_user.id
    now = time.time()
    
    # Variable global temporal en RAM (No persistente)
    if not hasattr(app, 'click_locks'): app.click_locks = {}
    
    last_click = app.click_locks.get(uid, 0)
    if now - last_click < 0.8: # 800ms cooldown
        return await q.answer("⏳ Calma...", show_alert=False)
    
    app.click_locks[uid] = now
    # ------------------------------------

    if data == "cancel": 
        url_storage.pop(cid, None) # Limpiar RAM
        await msg.delete()
        return

    if data.startswith("dl|"):
        d_storage = url_storage.get(cid)
        if not d_storage: return await q.answer("⚠️ El enlace expiró. Reenvía el link.", show_alert=True)
        
        url_target = d_storage['url']
        await msg.delete()
        
        # Limpiar RAM antes de descargar, ya tenemos los datos en d_storage
        url_storage.pop(cid, None)
        
        # Pasamos estado de fast
        d_storage['fast_enabled'] = conf.get('fast_enabled', True)
        
        asyncio.create_task(procesar_descarga(c, cid, url_target, data.split("|")[1], d_storage, msg))
        return

    # --- CALLBACKS MENÚ ADMIN ---
    if data == "menu|admin":
        if uid != OWNER_ID: return await q.answer("🔒", show_alert=True)
        
        # Obtener stats
        try:
             # Hack rápido: leer de base de datos en RAM para active (aproximado)
             active_c = len(url_storage)
             # Leer de Firebase para usuarios
             from firebase_service import get_bot_config, db
             # Stats doc
             st_doc = db.collection('bot_settings').document('stats').get()
             u_count = st_doc.to_dict().get('user_count', 0) if st_doc.exists else 0
             
             txt = (f"👮‍♂️ **Panel de Control**\n\n"
                    f"👥 **Usuarios Totales:** `{u_count}`\n"
                    f"⬇️ **Descargas Activas:** `{active_c}`\n\n"
                    f"🆔 **Tu ID:** `{uid}`\n"
                    f"⚠️ **Para añadir admin:** `/setsudo [ID]`")
             
             await msg.edit(text=txt, reply_markup=InlineKeyboardMarkup([
                 [InlineKeyboardButton("🔙 Volver", callback_data="menu|main")]
             ]))
        except Exception as e:
             await q.answer(f"Error Stats: {e}", show_alert=True)
        return

    # --- CALLBACKS CONFIG TOGGLE ---
    if data == "toggle|html": conf['html_mode'] = not conf.get('html_mode', False)
    elif data == "toggle|meta": conf['meta'] = not conf.get('meta', True)
    elif data == "toggle|fast": conf['fast_enabled'] = not conf.get('fast_enabled', True)
    elif data == "toggle|doc": conf['doc_mode'] = not conf.get('doc_mode', False)
    elif data == "toggle|group": conf['group_mode'] = not conf.get('group_mode', True)
    # elif data == "toggle|replay": conf['replay_enabled'] = not conf.get('replay_enabled', False) # Eliminado
    elif data == "toggle|lang": conf['lang'] = 'es' if conf.get('lang', 'es') == 'orig' else 'orig'
    elif data == "toggle|fmt": conf['fmt'] = 'mp3' if conf.get('fmt', 'mp4') == 'mp4' else 'mp4'

    # Save Config on Change (Toggles only)
    if data.startswith("toggle|"):
         from firebase_service import save_user_config_fb
         asyncio.create_task(save_user_config_fb(cid, conf))
         # Auto-refresh menu for toggles
         try: await msg.edit_reply_markup(gen_kb(conf))
         except: pass
    
    elif data == "menu|auto":
        return await msg.edit_text("⚙️ **Auto-Descarga**", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🌟 Máxima Calidad", callback_data="set_auto|max")],
            [InlineKeyboardButton("📉 Mínimo Peso", callback_data="set_auto|min")],
            [InlineKeyboardButton("🔴 Desactivar", callback_data="set_auto|off")],
            [InlineKeyboardButton("🔙 Volver", callback_data="menu|main")]
        ]))
    
    elif "set_auto" in data:
        v = data.split("|")[1]
        conf['q_auto'] = None if v == "off" else v
        
        # Save and Refresh
        from firebase_service import save_user_config_fb
        asyncio.create_task(save_user_config_fb(cid, conf))
        
        # Return to main menu to show change
        await msg.edit_text("⚙️ **Configuración Actualizada**", reply_markup=gen_kb(conf))

    # --- HANDLERS MODO PARTY ---
    elif data == "menu|mflow":
        # Disparar Catálogo en Page 0
        from manga_service import get_all_mangas_paginated
        
        await q.answer("🔄 Cargando catálogo...", show_alert=False)
        mangas = await get_all_mangas_paginated()
        
        if not mangas:
             return await q.answer("⚠️ Catálogo vacío o error de conexión.", show_alert=True)
        
        # Guardar en Storage
        if not url_storage.get(cid): url_storage[cid] = {}
        url_storage[cid]['catalog_list'] = mangas
        
        # Simular navegación a página 0
        # Reutilizamos lógica de visualización que ya existe en catalog|nav
        # O llamamos manualmente a la función si la extraemos, pero por ahora hack rápido:
        # Editamos mensaje para activar el modo catalogo visual
        
        # PRECARGA:
        page = 0
        current = mangas[page]
        
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("⬅️", callback_data=f"catalog|nav|{len(mangas)-1}"),
                InlineKeyboardButton(f"1 / {len(mangas)}", callback_data="ignore"),
                InlineKeyboardButton("➡️", callback_data=f"catalog|nav|{page+1}")
            ],
            [InlineKeyboardButton("📥 VER MANGA", callback_data=f"catalog|sel|{current['id']}")],
            [InlineKeyboardButton("🔍 Buscar", callback_data="catalog|search"),
             InlineKeyboardButton("🔙 Salir", callback_data="menu|main")]
        ])
        
        txt = (f"📚 **Twisted Brody Manga Flow**\n\n"
               f"📌 **{current['title']}**\n"
               f"👤 {current['author']}")
        
        cover_url = current.get('cover')
        if cover_url and cover_url.startswith("http"):
             try:
                 # Al venir de texto (menú), intentamos editar a foto si se puede, o borrar y mandar foto
                 await msg.delete()
                 await c.send_photo(cid, cover_url, caption=txt, reply_markup=kb)
             except:
                 await c.send_message(cid, txt, reply_markup=kb)
        else:
            await msg.edit_text(txt, reply_markup=kb)
        return

    elif data == "menu|party_on":
        conf['party_mode'] = True
        await msg.edit_text("✂️ **Modo Party Activo**\n\nEnvía un video (archivo) y te preguntaré en cuántas partes cortarlo.", reply_markup=gen_kb(conf, uid))
        return

    elif data == "menu|party_off":
        conf['party_mode'] = False
        await msg.edit_text("⚙️ **Panel de Configuración**", reply_markup=gen_kb(conf, uid))
        return

    # --- SELECCION PARTY ---
    elif "party_sel" in data:
        mode = data.split("|")[1]
        cid = msg.chat.id
        
        # Actualizar estado
        if cid in url_storage:
             url_storage[cid]['party_step'] = 'wait_value'
             url_storage[cid]['mode'] = mode
             
        txt_map = {
            'parts': "🧩 **¿En cuántas partes?**\nEnvía el número (ej: 2, 3...)",
            'min': "⏱ **¿Cada cuántos MINUTOS?**\nEnvía los minutos (ej: 10, 30...)",
            'sec': "⏱ **¿Cada cuántos SEGUNDOS?**\nEnvía los segundos (ej: 30, 90...)",
            'range': "✂️ **¿Qué rango cortar?**\nEnvía los tiempos Inicio y Fin.\n\nEjemplos:\n• `10 - 20` (segundos 10 a 20)\n• `01:00 - 01:30` (Minuto 1 a 1:30)\n• `10:00 a 10:30`"
        }
        await msg.edit_text(txt_map.get(mode, "Error."))
        return
    # ---------------------------




        



    # --- MENÚ MANGA FLOW ---
    elif "manga_sel" in data:
        # data format: manga_sel|CONTAINER|QUALITY (ej: manga_sel|zip|webp)
        # o manga_sel|CONTAINER (ej: manga_sel|zip) -> Muestra submenu calidad
        
        parts = data.split("|")
        
        cid = msg.chat.id
        st = url_storage.get(cid)
        if not st or 'manga_data' not in st:
            return await q.answer("⚠️ La sesión expiró. Reenvía el link.", show_alert=True)
        manga_data = st['manga_data']

        # CASO 1: Selección de Contenedor (ZIP o PDF)
        if len(parts) == 2:
            container = parts[1] # zip o pdf
            
            # Generar Submenú de Calidades
            import copy
            kb_quality = InlineKeyboardMarkup([
                [InlineKeyboardButton("💎 Original", callback_data=f"manga_sel|{container}|original")],
                [InlineKeyboardButton("⚡ WebP (Optimizado)", callback_data=f"manga_sel|{container}|webp")],
                [InlineKeyboardButton("🖼 PNG", callback_data=f"manga_sel|{container}|png"),
                 InlineKeyboardButton("📸 JPG", callback_data=f"manga_sel|{container}|jpg")],
                [InlineKeyboardButton("🔙 Atrás", callback_data="manga_back")]
            ])
            
            icon = "📦"
            txt_cont = "ZIP"
            if container == "pdf":
                icon = "📄"
                txt_cont = "PDF"
            elif container == "img":
                icon = "🖼"
                txt_cont = "Imágenes"
            
            await msg.edit_text(
                f"{icon} **Selecciona Calidad para {txt_cont}:**\n\n"
                f"📌 **{manga_data['title']}**",
                reply_markup=kb_quality
            )
            return

        # CASO 2: Selección Final (Contenedor + Calidad)
        elif len(parts) == 3:
            container = parts[1]
            fmt = parts[2]
            
            # Ack callback
            await q.answer(f"Descargando {container.upper()} ({fmt})...")
            await msg.delete()
            
            status_msg = await c.send_message(cid, f"⏳ **Iniciando descarga {container.upper()} [{fmt.upper()}]...**")
            
            # Ejecutar en background task
            # Pasamos container y fmt a la función
            task = asyncio.create_task(process_manga_download(
                c, cid, manga_data, container, fmt, status_msg, 
                doc_mode=conf.get('doc_mode', False),
                group_mode=conf.get('group_mode', True)
            ))
            add_active(cid, status_msg.id, task)
            task.add_done_callback(lambda t: remove_active(cid, status_msg.id))
            return
    
    elif data == "manga_back":
        cid = msg.chat.id
        st = url_storage.get(cid)
        if not st or 'manga_data' not in st:
             return await msg.delete() # Expiró

        meta = st['manga_data']
        # Restaurar Menú Principal
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📦 Descargar ZIP", callback_data="manga_sel|zip"),
             InlineKeyboardButton("📄 Descargar PDF", callback_data="manga_sel|pdf")],
            [InlineKeyboardButton("🖼 Ver Imágenes", callback_data="manga_sel|img")],
            [InlineKeyboardButton("🔙 Cancelar", callback_data="cancel")]
        ])
        
        txt = (f"📚 **Manga Encontrado**\n\n"
               f"📌 **Título:** {meta['title']}\n"
               f"👤 **Autor:** {meta['author']}\n\n"
               f"Elige el tipo de archivo:")
        
        # Intentar editar con la foto si es posible, o crear nuevo mensaje si necesitamos foto
        # Al editar mensaje con foto, usamos InputMediaPhoto si ya tenía foto.
        # Simplificación: Editamos solo texto/markup. La foto se queda.
        try:
            await msg.edit_caption(caption=txt, reply_markup=kb)
        except:
             # Si no tenía caption (era texto puro), editamos texto
             await msg.edit_text(txt, reply_markup=kb)
        return

    elif data == "menu|main": pass
    elif data == "start": pass # Para el botón de volver del start

    elif data == "menu|main": pass
    elif data == "start": pass # Para el botón de volver del start

    # --- CATALOGO MANGA HANDLERS ---
    elif data.startswith("catalog|"):
        from manga_service import get_all_mangas_paginated, get_manga_metadata
        
        mode = data.split("|")[1]
        
        if mode == "home" or mode == "nav":
            # catalog|nav|PAGE_INDEX
            page = 0
            if mode == "nav": page = int(data.split("|")[2])
            
            # Obtener lista (Cachear esto en memoria sería ideal, pero por ahora directo)
            # Como es paginado visual, traemos todo y mostramos 1.
            # OPTIMIZACIÓN: Guardar lista en url_storage para no pedir a Firebase en cada click
            
            st = url_storage.get(cid)
            mangas = []
            if st and 'catalog_list' in st:
                mangas = st['catalog_list']
            else:
                await q.answer("🔄 Cargando catálogo...", show_alert=False)
                mangas = await get_all_mangas_paginated()
                if not mangas:
                     return await q.answer("⚠️ Catálogo vacío o error de conexión.", show_alert=True)
                # Save to session (expire after X time? For now keep it simple)
                if not st: url_storage[cid] = {}
                url_storage[cid]['catalog_list'] = mangas
            
            # Validar índice
            if page < 0: page = len(mangas) - 1
            if page >= len(mangas): page = 0
            
            current = mangas[page]
            
            # Botonera
            kb = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("⬅️", callback_data=f"catalog|nav|{page-1}"),
                    InlineKeyboardButton(f"{page+1} / {len(mangas)}", callback_data="ignore"),
                    InlineKeyboardButton("➡️", callback_data=f"catalog|nav|{page+1}")
                ],
                [InlineKeyboardButton("📥 VER MANGA", callback_data=f"catalog|sel|{current['id']}")],
                [InlineKeyboardButton("🔍 Buscar", callback_data="catalog|search"),
                 InlineKeyboardButton("🔙 Salir", callback_data="menu|main")]
            ])
            
            txt = (f"📚 **Twisted Brody Manga Flow**\n\n"
                   f"📌 **{current['title']}**\n"
                   f"👤 {current['author']}")
            
            # --- SMART LOGIC: CACHE -> URL -> FALLBACK ---
            cover_url = current.get('cover')
            mid = current['id']
            
            # 1. Check Cache
            cached_data = await get_cached_file(f"manga_{mid}", "cover_id")
            
            if cached_data:
                # INSTANT RENDER (Cached File ID)
                try:
                    media = InputMediaPhoto(cached_data, caption=txt)
                    await msg.edit_media(media, reply_markup=kb)
                except:
                    # Fallback si edit falla: borrar y enviar
                    await msg.delete()
                    await c.send_photo(cid, cached_data, caption=txt, reply_markup=kb)
                return

            # 2. Check URL or Fallback to Chapter 1
            if not cover_url or not cover_url.startswith("http"):
                # INTENTAR RECUPERAR PORTADA DE CAPITULO 1
                try:
                    from manga_service import get_manga_chapters
                    chaps = await get_manga_chapters(mid)
                    if chaps and chaps[0].get('original'):
                        cover_url = chaps[0]['original'][0]
                        # Actualizar en memoria para navegación futura rápida
                        current['cover'] = cover_url 
                except: pass
            
            # 3. Download & Cache
            if cover_url and cover_url.startswith("http"):
                 try:
                     # Descarga manual para cachear
                     async with aiohttp.ClientSession() as session:
                             async with session.get(cover_url) as resp:
                                 if resp.status == 200:
                                     photo_bytes = BytesIO(await resp.read())
                                     photo_bytes.name = "cover_cat.jpg"
                                     
                                     # Borrar anterior para enviar foto nueva (Edit media con archivo es complejo a veces)
                                     await msg.delete()
                                     sent = await c.send_photo(cid, photo_bytes, caption=txt, reply_markup=kb)
                                     
                                     # AUTO-CACHE
                                     if sent and sent.photo:
                                         await save_cached_file(f"manga_{mid}", "cover_id", sent.photo.file_id)
                                 else:
                                     await msg.edit_text(txt + "\n\n⚠️ Portada no disponible.", reply_markup=kb)
                 except Exception as e:
                     print(f"Error cover catalog: {e}")
                     await msg.edit_text(txt, reply_markup=kb)
            else:
                await msg.edit_text(txt + "\n\n🚫 Sin portada.", reply_markup=kb)
            return

        elif mode == "sel":
            mid = data.split("|")[2]
            # Recuperar metadata full (si hace falta) o usar la lista
            # Reutilizamos el flujo de "manga_sel"
            # Necesitamos poner 'manga_data' en storage
            
            st = url_storage.get(cid)
            mangas = st.get('catalog_list', [])
            target = next((m for m in mangas if m['id'] == mid), None)
            
            if not target: return await q.answer("⚠️ Error seleccionando.", show_alert=True)
            
            url_storage[cid]['manga_data'] = target
            
            # Disparar menú de descarga (reutilizando lógica existente)
            # Llamamos al handler de "manga_back" para mostrar el menú inicial de opciones
            # Hack: Modificamos callback data y relanzamos? O replicamos código?
            # Replicamos código limpio:
            
            kb_dl = InlineKeyboardMarkup([
                [InlineKeyboardButton("📦 Descargar ZIP", callback_data="manga_sel|zip"),
                 InlineKeyboardButton("📄 Descargar PDF", callback_data="manga_sel|pdf")],
                [InlineKeyboardButton("🖼 Ver Imágenes", callback_data="manga_sel|img")],
                [InlineKeyboardButton("🔙 Volver al Catálogo", callback_data=f"catalog|home")]
            ])
            
            txt_dl = (f"📚 **{target['title']}**\n"
                     f"👤 {target['author']}\n\n"
                     f"⬇️ **Selecciona formato:**")
            
            await msg.edit_caption(txt_dl, reply_markup=kb_dl)
            return

    # --- HANDLER SYNC SETUP BUTTON REMOVED ---
    elif data == "setup_dump":
        return await q.answer("❌ Función desactivada.", show_alert=True)

    await msg.edit_text("⚙️ **Panel de Configuración**", reply_markup=gen_kb(conf))
    
# --- USER PROFILE COMMAND ---
@app.on_message(filters.command("user"))
async def user_profile_cmd(c, m):
    try:
        uid = m.from_user.id
        fname = m.from_user.first_name
        
        # Obtener stats globales
        from firebase_service import get_global_stats
        g_stats = await get_global_stats()
        total_users = g_stats.get('user_count', '???')
        
        # Determinar Rol
        role = "👤 Usuario Standard"
        msg_role = ""
        
        if uid == OWNER_ID:
            role = "👑 Creador / Moderador"
            msg_role = "\n\n✨ **Gracias por mantener vivo al bot, Creador.**"
        
        # Texto
        txt = (f"🆔 **Perfil de Usuario**\n\n"
               f"👤 **Nombre:** {fname}\n"
               f"🔢 **ID:** `{uid}`\n"
               f"🏷 **Rango:** {role}\n\n"
               f"📊 **Usuarios Totales del Bot:** `{total_users}`"
               f"{msg_role}")
               
        # Enviar Foto
        icon_path = os.path.join(BASE_DIR, "icons", "@twistedbrody.png")
        if os.path.exists(icon_path):
            await m.reply_photo(
                photo=icon_path, 
                caption=txt,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📢 Canal Oficial", url="https://t.me/twistedbrody"),
                     InlineKeyboardButton("🐦 Twitter / X", url="https://x.com/TwistedBrody")]
                ])
            )
        else:
            await m.reply(
                txt,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📢 Canal Oficial", url="https://t.me/twistedbrody"),
                     InlineKeyboardButton("🐦 Twitter / X", url="https://x.com/TwistedBrody")]
                ])
            )
            
    except Exception as e:
        await m.reply(f"❌ Error perfil: {e}")

@app.on_message(filters.command("start"))
async def start(c, m):
    try:
        from pyrogram.types import MenuButtonDefault
        await c.set_chat_menu_button(
            chat_id=m.chat.id,
            menu_button=MenuButtonDefault()
        )
    except Exception as e:
        print(f"⚠️ Error setting menu button: {e}")
    
    # WRAP WHOLE LOGIC TO PREVENT CRASHES
    try:
        # REGISTRO DE USUARIO Y BIENVENIDA
        # Registramos igual para tener datos, pero la respuesta varía.
        is_new, user_count, name_changed = await register_user(
            m.from_user.id, 
            m.from_user.first_name, 
            m.from_user.username
        )
        
        uid = m.from_user.id
        fname = m.from_user.first_name

        # --- LÓGICA CREADOR ---
        if uid == OWNER_ID:
            if name_changed:
                await m.reply(f"👀 **¡Vaya! Te cambiaste el nombre, qué bueno. Un gusto, {fname}.**")
            else:
                # Validar si ya saludamos hoy
                from datetime import datetime
                today_str = datetime.now().strftime("%Y-%m-%d")
                
                # Usamos la config local cargada (get_config) que ya tiene datos de FB
                u_conf = get_config(m.chat.id)
                last_greet = u_conf.get('last_greeting_date')
                
                if last_greet != today_str:
                    # SALUDAR
                    try:
                        await m.reply_photo(
                            photo=os.path.join(BASE_DIR, "icons", "@twistedbrody.png"),
                            caption=f"👋 **Hola Creador, un gusto.**\n\n¿Qué quieres hacer hoy? 🫡",
                        )
                        await asyncio.sleep(1)
                        
                        # Actualizar fecha y guardar
                        u_conf['last_greeting_date'] = today_str
                        from firebase_service import save_user_config_fb
                        await save_user_config_fb(m.chat.id, u_conf)
                        
                    except: pass
                else:
                    # Ya saludamos hoy, no hacemos nada extra, pasamos directo al menu
                    pass
                
        # --- LÓGICA USUARIO NORMAL ---
        else:
            # 1. BIENVENIDA NUEVOS
            if is_new:
                try:
                    await m.reply_photo(
                        photo=os.path.join(BASE_DIR, "icons", "@twistedbrody.png"),
                        caption=f"👋 **¡Hola {m.from_user.mention}!**\n\n🎉 Eres el usuario número **#{user_count}**.\n\n⚡ Bienvenido a **Twisted Brody Bot Pro**.",
                        reply_markup=InlineKeyboardMarkup([
                            [InlineKeyboardButton("📢 Canal Oficial", url="https://t.me/twistedbrody"),
                             InlineKeyboardButton("🐦 Twitter / X", url="https://x.com/TwistedBrody")]
                        ])
                    )
                    await asyncio.sleep(1.5)
                except Exception as e:
                    print(f"⚠️ Error enviando bienvenida: {e}")

            # 2. DETECCIÓN CAMBIO DE NOMBRE
            elif name_changed:
                await m.reply(f"👀 **¡Vaya, cambiaste tu nombre usuario ! Actualizado.**")

    except Exception as ex:
        print(f"⚠️ Error crítico en lógica de Bienvenida: {ex}")
        # NO RE-RAISE, para que al menos salga el menú

    # 3. MENÚ PRINCIPAL (SIEMPRE SE MUESTRA DESPUÉS)
    # Para el creador el menu tambien sale, pero el mensaje anterior fue distinto.
    
    uid = m.from_user.id # Asegurar variable
    menu_caption = "⚙️ **Configuración Bot Pro**"
    if uid == OWNER_ID: menu_caption = "⚙️ **Panel de Control (Modo Dios)**"

    try:
        await m.reply_photo(
            photo=os.path.join(BASE_DIR, "icons", "@twistedbrody.png"),
            caption=menu_caption,
            reply_markup=gen_kb(get_config(m.chat.id), uid)
        )
    except Exception as e:
         await m.reply(menu_caption, reply_markup=gen_kb(get_config(m.chat.id), uid))
         print(f"⚠️ Error enviando menú foto (fallback texto): {e}")



# --- AUTO-CONFIG ON JOIN ---
@app.on_chat_member_updated()
async def auto_config_on_join(c, chat_member):
    """
    Detecta cuando agregan al bot a un canal y lo configura automáticamente como backup.
    """
    try:
        if not chat_member.new_chat_member: return
        
        # Verificar si somos nosotros
        me = await c.get_me()
        if chat_member.new_chat_member.user.id == me.id:
            # SECURITY: CHEQUEAR SI QUIEN AÑADIÓ ES EL OWNER
            adder = chat_member.from_user
            if adder.id != OWNER_ID:
                try:
                    await c.send_message(
                        chat_member.chat.id, 
                        "❌ **Acceso Denegado**\nSolo mi Creador puede agregarme a grupos o canales.\n👋 **Me voy.**"
                    )
                    await c.leave_chat(chat_member.chat.id)
                    print(f"🚫 Bot añadido por no-owner ({adder.id}). Saliendo de {chat_member.chat.title}...")
                except Exception as e:
                    print(f"⚠️ Error saliendo de chat no autorizado: {e}")
                return

            # Solo si nos hacen admin o miembro (canales) & APPROVED OWNER
            status = chat_member.new_chat_member.status
            if status in [enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.MEMBER]:
                chat_id = chat_member.chat.id
                title = chat_member.chat.title
                
                # Guardar en Config
                await save_bot_config("backup_channel_id", chat_id)
                
                # Notificar al canal
                try:
                    await c.send_message(
                        chat_id, 
                        f"✅ **Twisted Brody Configurado**\n\nEste canal ha sido establecido como **Base de Datos de Respaldo**.\n🆔 ID: `{chat_id}`" 
                    )
                except:
                    pass # Si no tenemos permisos para escribir, no importa, la config ya se guardó
                    
                print(f"✅ Auto-Configuración Exitosa para: {title} ({chat_id})")
    except Exception as e:
        print(f"⚠️ Error en Auto-Config: {e}")

@app.on_message(filters.command("setbackup"))
async def set_backup_channel_cmd(c, m):
    """
    Comando para configurar el canal de respaldo.
    """
    target_id = None
    
    # 0. Security Check
    if m.from_user.id != OWNER_ID:
        return await m.reply("❌ Acceso Denegado\nEste comando es exclusivo para el Creador.")

    # 1. Verificar si responde a un mensaje reenviado
    if m.reply_to_message and m.reply_to_message.forward_from_chat:
        target_id = m.reply_to_message.forward_from_chat.id
        title = m.reply_to_message.forward_from_chat.title
        
    # 2. Verificar argumento de texto
    elif len(m.command) > 1:
        try:
            target_id = int(m.command[1])
            title = f"ID: {target_id}"
        except:
             return await m.reply("❌ ID Inválido. Usa `/setbackup -100xxxxx`")
    
    if not target_id:
        # Check current config
        from firebase_service import get_bot_config
        curr_conf = await get_bot_config()
        curr_id = curr_conf.get('backup_channel_id', 'No configurado')
        
        return await m.reply(f"ℹ️ **Configuración Actual**\n\n🆔 **Canal Backup:** `{curr_id}`\n\n**Para cambiarlo:**\n1. Reenvía un mensaje del canal y responde `/setbackup`\n2. O usa `/setbackup -100xxxxxx`")

    try:
        # Verificar acceso
        chat = await c.get_chat(target_id)
        chat_title = chat.title or title
        
        # Guardar en Firebase
        success = await save_bot_config("backup_channel_id", target_id)
        
        if success:
             await m.reply(f"✅ **Canal de Respaldo Configurado**\n\n📌 **Canal:** {chat_title}\n🆔 **ID:** `{target_id}`\n\nEl bot enviará copias **silenciosas** aquí.")
        else:
             await m.reply("❌ Error guardando en base de datos.")
             
    except Exception as e:
        await m.reply(f"⚠️ **Error:** No tengo acceso a ese canal.\nERROR: `{e}`\nAsegúrate de que soy **Administrador**.")

# --- SYNC MASTER COMMAND REMOVED ---
# --- EXPLICIT SETUP COMMAND REMOVED ---
# --- RECOVER COMMAND REMOVED ---
# --- SETUP FORWARD LISTENER REMOVED ---

@app.on_message(filters.command("id"))
async def id_command(c, m):
    """Muestra el ID del chat actual (útil para configurar DUMP_CHAT_ID)"""
    await m.reply_text(f"🆔 **ID del Chat:** `{m.chat.id}`")

@app.on_message(filters.command("menu"))
async def menu_help(c, m):
    help_text = (
        "📖 **Guía de Botones del Bot**\n\n"
        "Aquí tienes una explicación de cada función del panel:\n\n"
        "📝 **Metadatos (On/Off)**\n"
        "• 🟢 **Activo:** Añade Título, Resolución ⚙️, Duración ⏱ y Tags #️⃣ al video.\n"
        "• 🔴 **Inactivo:** Envía el video sin descripción extra.\n\n"
        "🚀 **Fast (Ultra Velocidad)**\n"
        "• 🟢 **Activo:** Descarga usando 16 conexiones simultáneas (Turbo).\n"
        "• 🔴 **Inactivo:** Modo estándar (Monohilo de yt-dlp).\n\n"
        "📄 **Modo Documento**\n"
        "• 🟢 **Activo:** Envía el archivo como documento (sin compresión/preview).\n"
        "• 🔴 **Inactivo:** Envía como video (streamable).\n\n"
        "⚡ **Modo Turbo (Automático)**\n"
        "• Se activa solo para enlaces `.m3u8` (Jav/Surrit).\n"
        "• Usa un motor especial optimizado para streams.\n\n"
        "📊 **Monitor de Progreso**\n"
        "• Verás en vivo: Porcentaje %, Velocidad ⚡ y Tiempo Restante ⏳.\n"
        "• Se actualiza cada ~4 segundos.\n\n"
        "⚙️ **Auto (Máx/Mín/Desact.)**\n"
        "• **Máx:** Descarga automática la MEJOR calidad.\n"
        "• **Mín:** Descarga automática la calidad más LIGERA.\n"
        "• **Desact.:** Pregunta siempre qué calidad descargar.\n\n"
        "➖➖➖➖➖➖➖➖➖➖\n\n"
        "⌨️ **LISTA DE COMANDOS**\n\n"
        "🔹 **Comandos Públicos:**\n"
        "• `/start` - Inicia el bot y muestra el menú principal.\n"
        "• `/menu` - Muestra esta guía de ayuda.\n"
        "• `/id` - Muestra el ID numérico de este chat.\n"
        "• `/user` - Muestra tu perfil de usuario y estadísticas básicas.\n"
        "• `/cancel` - Cancela todas tus descargas activas.\n\n"
        "👑 **Solo Creador (Owner):**\n"
        "• `/setsudo [ID]` - Otorga permisos de administrador a un usuario.\n"
        "• `/setbackup` - Configura el canal de respaldo (Base de Datos).\n"
        "• `/backup_mangas` - Respaldo Masivo Inteligente (ZIPs).\n"
        "• `/warmup` - Escanea y cachea las portadas de los mangas.\n"
    )
    await m.reply_text(help_text)

# --- SETSUDO COMMAND ---
@app.on_message(filters.command("setsudo"))
async def setsudo_cmd(c, m):
    if m.from_user.id != OWNER_ID: 
        return await m.reply("❌ **Acceso Denegado**\nEste comando es exclusivo para el Creador.")
    
    if len(m.command) < 2:
        return await m.reply("⚠️ Uso: `/setsudo [ID_DEL_USUARIO]`")
    
    try:
        new_admin = int(m.command[1])
        # Guardar en Firebase (Por simplicidad usaremos 'bot_settings/global_config' -> admins array)
        from firebase_service import db
        
        doc_ref = db.collection('bot_settings').document('global_config')
        # Atomically add to array
        from firebase_admin import firestore
        doc_ref.set({'admins': firestore.ArrayUnion([new_admin])}, merge=True)
        
        await m.reply(f"👮‍♂️ **Nuevo Administrador Añadido**\n🆔 `{new_admin}`\n\nAhora tiene acceso a funciones de creador.")
    except Exception as e:
        await m.reply(f"❌ Error: {e}")

# Scan command removed

@app.on_message(filters.command("cancel"))
async def cancel_command(c, m):
    count = await cancel_all(m.chat.id)
    url_storage.pop(m.chat.id, None)
    if count > 0:
        await m.reply(f"🛑 **Se cancelaron {count} descargas activas.**\nCola limpia.")
    else:
        await m.reply("🤷‍♂️ No tienes descargas activas.")

# --- MANUAL WARMER COMMAND ---
@app.on_message(filters.command("warmup"))
async def warmup_cmd(c, m):
    # Security Check
    if m.from_user.id != OWNER_ID:
        return await m.reply("❌ **Acceso Denegado**\nEste comando es exclusivo para el Creador.")
    
    from config import DUMP_CHAT_ID
    if not DUMP_CHAT_ID:
        return await m.reply("❌ Error: No se ha configurado DUMP_CHAT_ID para el warmer.")
    
    await m.reply("🔥 **Iniciando Escaneo de Portadas (Manual)**\n\nEl bot revisará todos los mangas y cacheará las imágenes faltantes en segundo plano.")
    
    from manga_service import warm_covers_background
    # Ejecutamos como tarea de fondo para no bloquear
    asyncio.create_task(warm_covers_background(c, DUMP_CHAT_ID, single_run=True))

# --- GLOBALS ---
STOP_BACKUP = False

# ... (Existing code) ...

# --- BACKUP MANGAS COMMAND (ZIP MASTER) ---
# --- CANCEL COMMAND ---
@app.on_message(filters.command("cancel"))
async def cancel_cmd(c, m):
    """Cancela descargas activas y procesos de backup."""
    global STOP_BACKUP
    STOP_BACKUP = True
    
    chat_id = m.chat.id
    user_id = m.from_user.id
    
    # Cancelar descargas de usuario (según lógica en database.py)
    n = cancel_all(chat_id)
    
    msg = f"🛑 **{n} procesos cancelados.**\nSe han detenido las descargas en cola."
    
    if m.from_user.id == OWNER_ID:
        msg += "\n🛑 **Modo Respaldo Detenido.**"
        
    await m.reply(msg)

# --- BACKUP MANGAS COMMAND (ZIP MASTER) ---
@app.on_message(filters.command("backup_mangas"))
async def backup_mangas_cmd(c, m):
    """Respalda TODOS los mangas en el canal de Backup (Formato ZIP Maestro)."""
    global STOP_BACKUP
    STOP_BACKUP = False # Reset flag on start
    
    # 1. Security Check
    if m.from_user.id != OWNER_ID:
        return await m.reply("❌ Acceso Denegado\nEste comando es exclusivo para el Creador.")
    
    # 2. Config Check
    from firebase_service import get_bot_config
    conf = await get_bot_config()
    bk_id = conf.get('backup_channel_id')
    if not bk_id:
        return await m.reply("❌ **Error:** No has configurado un canal de respaldo.\nUsa `/setbackup` primero.")

    status_msg = await m.reply("🚀 **Iniciando Respaldo Masivo (ZIP Maestro)...**\n🔍 Escaneando biblioteca...")
    
    # 3. Get All Mangas
    from manga_service import get_all_mangas_paginated, ensure_backup_exists
    
    # Obtener catálogo completo
    all_mangas = await get_all_mangas_paginated()
    
    if not all_mangas:
        return await status_msg.edit("⚠️ No encontré mangas en la base de datos.")
    
    total = len(all_mangas)
    processed = 0
    skipped = 0
    errors = 0
    
    await status_msg.edit(f"📦 **Respaldo Iniciado**\n📚 Total Mangas: {total}\n⏳ Procesando...")
    
    start_time = time.time()
    
    # 4. Loop
    for idx, manga in enumerate(all_mangas):
        # CHECK CANCEL FLAG
        if STOP_BACKUP:
             await status_msg.edit("🛑 **Respaldo Cancelado por Usuario.**")
             return

        try:
            mid = manga['id']
            title = manga['title']
            
            # Update status cada 5
            if idx % 5 == 0:
                elapsed = int(time.time() - start_time)
                await status_msg.edit(f"📦 **Progreso de Respaldo**\n"
                                      f"📊 {idx}/{total} Procesados\n"
                                      f"✅ {processed} Nuevos | ⏩ {skipped} Saltados | ❌ {errors} Errores\n"
                                      f"⏱ Tiempo: {elapsed}s\n"
                                      f"🔄 Actual: {title}")
            
            # Helper Callback para status detallado (opcional, por ahora silencioso)
            async def dummy_cb(txt): pass 
            
            # Execute Backup Logic
            fid, was_new = await ensure_backup_exists(c, mid, bk_id, status_callback=dummy_cb)
            
            if was_new:
                processed += 1
                # Anti-flood hard pause tras subida
                await asyncio.sleep(4) 
            else:
                if fid: skipped += 1
                else: errors += 1
            
            # Pequeña pausa siempre
            await asyncio.sleep(0.5)
            
        except Exception as e:
            print(f"Error backup loop {manga.get('title')}: {e}")
            errors += 1
            await asyncio.sleep(2)
            
    await status_msg.edit(f"✅ **Respaldo Finalizado**\n\n"
                          f"📚 Total: {total}\n"
                          f"🆕 Respaldados: {processed}\n"
                          f"⏩ Ya existían: {skipped}\n"
                          f"❌ Fallidos: {errors}")

@app.on_message(filters.regex(r"^/(\w+)"))
async def hashtag_replay_handler(c, m):
    tag = m.matches[0].group(1).lower()
    
    # 1. PRIMERO: Ignorar comandos reservados (debe pasar a sus handlers específicos)
    if tag in ['start', 'inicio', 'menu', 'scan', 'help', 'settings', 'dl', 'cancel']:
        return
    
    # 2. Verificar si está habilitado
    cid = m.chat.id
    conf = get_config(cid)
    if not conf.get('replay_enabled'):
        return

    # 3. Buscar en DB
    if tag in hashtag_db:
        items = hashtag_db[tag]
        total = len(items)
        status_msg = await m.reply_text(f"🔄 **Encontrados {total} videos para #{tag}**\nReenviando en lotes...")
        
        # 4. Reenvío por lotes
        batch_size = 100
        
        from collections import defaultdict
        
        # Dividir en chunks de 100
        for i in range(0, total, batch_size):
            batch = items[i:i+batch_size]
            
            # Agrupar este batch por chat_id
            batches_by_chat = defaultdict(list)
            for item in batch:
                batches_by_chat[item['chat']].append(item['id'])
            
            for chat_origin, ids in batches_by_chat.items():
                try:
                    await c.forward_messages(
                        chat_id=cid,
                        from_chat_id=chat_origin,
                        message_ids=ids
                    )
                    await asyncio.sleep(1) # Pequeña pausa entre sub-lotes
                except Exception as e:
                    print(f"❌ Error re-enviando batch: {e}")
            
            await asyncio.sleep(4) # Pausa entre lotes grandes para evitar FloodWait
            
        await status_msg.edit(f"✅ **Reenvío de #{tag} finalizado.**")



# --- MANGA MINI APP HANDLER ---
@app.on_message(filters.service & filters.create(lambda _, __, m: m.web_app_data is not None))
async def web_app_data_handler(c, m):
    print(f"📦 Recibido WebAppData: {m.web_app_data.data}")
    from manga_service import handle_comic_request
    await handle_comic_request(c, m, m.web_app_data.data)

# --- PARTY MODE HANDLERS ---
@app.on_message(filters.video | filters.document)
async def party_video_handler(c, m):
    cid = m.chat.id
    conf = get_config(cid)
    
    if not conf.get('party_mode'):
        m.continue_propagation()
        return

    # Si es documento, filtrar por video pero ser flexible
    if m.document and m.document.mime_type and not m.document.mime_type.startswith("video"):
         m.continue_propagation()
         return 

    wait = await m.reply("⬇️ **Descargando video para Party Mode...**", quote=True)
    temp_dir = os.path.join(DATA_DIR, f"party_{cid}")
    if not os.path.exists(temp_dir): os.makedirs(temp_dir, exist_ok=True)
    
    fpath = await c.download_media(m, file_name=os.path.join(temp_dir, "input.mp4"))
    await wait.delete()
    
    if not fpath:
        await m.reply("❌ Error descargando.")
        return

    url_storage[cid] = {'party_step': 'wait_mode', 'file': fpath}
    
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⏱ Minutos", callback_data="party_sel|min"),
         InlineKeyboardButton("⏱ Segundos", callback_data="party_sel|sec")],
        [InlineKeyboardButton("🧩 Partes", callback_data="party_sel|parts")],
        [InlineKeyboardButton("✂️ Rango (Manual)", callback_data="party_sel|range")],
        [InlineKeyboardButton("🔙 Cancelar", callback_data="menu|party_off")]
    ])
    
    await m.reply("✂️ **Modo Party: ¿Cómo quieres cortar?**", quote=True, reply_markup=kb)



@app.on_message(filters.text & ~filters.regex(r"^/"))
async def party_text_handler(c, m):
    cid = m.chat.id
    conf = get_config(cid)
    
    if not conf.get('party_mode'):
        m.continue_propagation()
        return

    st = url_storage.get(cid)
    if not st or st.get('party_step') != 'wait_value':
        m.continue_propagation()
        return

    mode = st.get('mode', 'parts')
    
    try:
        # Lógica especial para RANGE
        if mode == 'range':
            # Parser simple: busca dos grupos de tiempos
            # Separadores comunes: "-", " a ", " to "
            import re
            txt = m.text.lower().replace(" a ", "-").replace(" to ", "-").strip()
            # Split
            parts_txt = txt.split("-")
            if len(parts_txt) != 2: raise ValueError("Formato inválido")
            
            start_t = parts_txt[0].strip()
            end_t = parts_txt[1].strip()
            
            # Simple check
            if not start_t or not end_t: raise ValueError("Tiempos vacíos")
            
            val = (start_t, end_t) # Guardamos tupla
            
        else:
            val = float(m.text.strip())
            if val <= 0: raise ValueError
            if mode == 'parts': val = int(val)
    except:
        await m.reply(f"❌ **Formato Incorrecto**\nPara {mode} revisa el ejemplo.")
        return

    from utils import split_video_generic, get_video_metadata, format_bytes
    fpath = st['file']
    w_orig, h_orig = get_video_metadata(fpath)
    
    # Estimación básica
    msg_txt = f"✂️ **Procesando corte ({mode}={val})...**"
    if mode == 'parts':
         total_size = os.path.getsize(fpath)
         est = format_bytes(total_size / val)
         msg_txt += f"\n⚖️ **Peso estimado:** ~{est} c/u"
    
    await m.reply(msg_txt)
    
    # BRANCH LÓGICA
    if mode == 'range':
        from utils import cut_video_range
        start_t, end_t = val
        cut_path = await asyncio.get_running_loop().run_in_executor(None, lambda: cut_video_range(fpath, start_t, end_t))
        
        parts = [cut_path] if cut_path else []
    else:
        parts = await asyncio.get_running_loop().run_in_executor(None, lambda: split_video_generic(fpath, mode, val))
    
    if parts:
        await m.reply(f"✅ **Generadas {len(parts)} partes.** Subiendo...")
        for p in parts:
            await c.send_video(cid, p, width=w_orig, height=h_orig)
            try: os.remove(p)
            except: pass
    else:
        await m.reply("❌ Error al cortar. (Verifica duración/formato)")
        
    try: os.remove(fpath)
    except: pass
    url_storage.pop(cid, None)

# --- NUEVA FUNCIÓN COMPARTIDA: MANGA MENU ---
async def show_manga_menu(c, m, manga_id, wait_msg=None):
    cid = m.chat.id
    conf = get_config(cid)
    
    # 0. OPTIMIZACION: Chequear Cache Metadata + Cover (Instant Menu)
    meta = None
    cover_fid = None 
    
    from firebase_service import get_cached_data
    cached_data = await get_cached_data(f"manga_{manga_id}")
    
    if cached_data and cached_data.get('meta') and cached_data.get('cover_id'):
        # Cache Hit Total!
        cm = cached_data['meta']
        meta = {
            'id': manga_id,
            'title': cm.get('title', 'Sin Título'),
            'author': cm.get('author', 'Desconocido'),
            'cover': None 
        }
        cover_fid = cached_data['cover_id']
        print(f"✨ Instant Cache Hit for Menu: {manga_id}")

    if not meta:
        if wait_msg: await wait_msg.edit("🔍 **Buscando Manga en Firebase...**")
        meta = await get_manga_metadata(manga_id)
    
    if not meta:
        msg_err = "❌ No se encontró el manga (Error API o ID inválido)."
        if wait_msg: return await wait_msg.edit(msg_err)
        else:
             # Respuesta mínima en modo silencio si falla
             return await c.send_message(cid, msg_err)
        
    # Guardar en Storage para el callback
    url_storage[cid] = {'manga_data': meta}
    
    # Borrar mensaje de espera si existe
    if wait_msg: await wait_msg.delete()

    # --- AUTO MODE CHECK ---
    # Si Auto = Max, descargamos ZIP Original directo
    if conf.get('q_auto') == 'max':
         status_msg = await c.send_message(cid, f"⚙️ **Auto-Max detectado:** Iniciando descarga ZIP Original...")
         # Start download directly
         task = asyncio.create_task(process_manga_download(
            c, cid, meta, 'zip', 'original', status_msg, 
            doc_mode=conf.get('doc_mode', False),
            group_mode=conf.get('group_mode', True)
         ))
         add_active(cid, status_msg.id, task)
         task.add_done_callback(lambda t: remove_active(cid, status_msg.id))
         return
    # -----------------------
    
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📦 Descargar ZIP", callback_data="manga_sel|zip"),
         InlineKeyboardButton("📄 Descargar PDF", callback_data="manga_sel|pdf")],
        [InlineKeyboardButton("🖼 Ver Imágenes", callback_data="manga_sel|img")],
        [InlineKeyboardButton("🔙 Cancelar", callback_data="cancel")]
    ])
    
    txt = (f"📚 **Manga Encontrado**\n\n"
           f"📌 **Título:** {meta['title']}\n"
           f"👤 **Autor:** {meta['author']}\n\n"
           f"Elige el tipo de archivo:")
    
    valid_cover = meta.get('cover') and meta['cover'].startswith("http")
    
    # --- SMART COVER FALLBACK ---
    # Si no hay portada explícita, usar la primera página del Cap 1
    if not valid_cover:
         try:
             # get_manga_chapters is imported globally? Checked file, it is in line 20.
             chapters = await get_manga_chapters(manga_id)
             if chapters:
                 first_ch = chapters[0]
                 # Try original then webp
                 if first_ch.get('original'):
                     meta['cover'] = first_ch['original'][0]
                     valid_cover = True
                 elif first_ch.get('webp'):
                     meta['cover'] = first_ch['webp'][0]
                     valid_cover = True
                 
                 # Actualizar storage con la nueva cover
                 url_storage[cid]['manga_data'] = meta
         except: pass

    # 0. CHECK CACHE FOR COVER
    sent_msg = None
    
    if cover_fid:
        try:
            sent_msg = await c.send_photo(cid, cover_fid, caption=txt, reply_markup=kb)
        except Exception as e:
            print(f"⚠️ Cache cover failed: {e}")
            cover_fid = None

    if not cover_fid and meta.get('cover'):
         # FIX: Descargar imagen localmente
         try:
             async with aiohttp.ClientSession() as session:
                 async with session.get(meta['cover']) as resp:
                     if resp.status == 200:
                         photo_bytes = BytesIO(await resp.read())
                         photo_bytes.name = "cover.jpg"
                         sent_msg = await c.send_photo(cid, photo_bytes, caption=txt, reply_markup=kb)
                         
                         # SAVE CACHE
                         if sent_msg and sent_msg.photo:
                             await save_cached_file(f"manga_{manga_id}", "cover_id", sent_msg.photo.file_id, meta={'title': meta['title'], 'author': meta['author']})
                     else:
                         # Fallback si falla descarga (403/404)
                           await c.send_message(cid, txt, reply_markup=kb)
         except Exception as e:
             print(f"⚠️ Error enviando cover {meta['cover']}: {e}")
             await c.send_message(cid, txt, reply_markup=kb)
    
    if not sent_msg:
         if not meta.get('cover') and not cover_fid:
              await c.send_message(cid, txt, reply_markup=kb)

# --- ID HANDLER SILENCIOSO ---
@app.on_message(filters.regex(r"^[a-zA-Z0-9]{20}$"))
async def direct_manga_id(c, m):
    cid = m.chat.id
    # Anti-spam
    ok, err = can_download(cid)
    if not ok: return
    
    url_storage.pop(cid, None)
    
    manga_id = m.text.strip()
    await show_manga_menu(c, m, manga_id, wait_msg=None)

@app.on_message(filters.text & (filters.regex("http") | filters.regex("www")))
async def analyze(c, m):
    cid = m.chat.id
    
    # --- ANTI-SPAM CHECK ---
    ok, err = can_download(cid)
    if not ok:
        return await m.reply(err, quote=True)
    # -----------------------

    # Clean previous data to prevent mix-ups
    url_storage.pop(cid, None)
    
    msg_txt = m.text
    # Detectar URL
    url_regex = r"(https?://\S+)"
    match = re.search(url_regex, msg_txt)
    if not match: return
    
    url = limpiar_url(match.group(1))
    
    wait_msg = await m.reply("⬇️ **Descargando...**", quote=True)
    
    # 1. FIX FACEBOOK
    if "facebook.com" in url or "fb.watch" in url:
        await wait_msg.edit("🔄 **Normalizando enlace de Facebook...**")
        url = await resolver_url_facebook(url)
    
    # LOAD CONFIG FIRST
    conf = get_config(cid)

    # --- AUTO-DOWNLOAD DIRECTO (Mediafire / MP4Upload / Links Directos) ---
    EXT_DIRECTAS = ('.mp4', '.mkv', '.webm', '.avi', '.flv', '.mov', '.wmv', 
                    '.mp3', '.m4a', '.wav', '.flac',
                    '.apk', '.zip', '.rar', '.7z', '.iso', '.pdf', '.doc', '.docx')
    
    es_link_directo = any(url.lower().endswith(ext) for ext in EXT_DIRECTAS)

    if "mediafire.com" in url or "mp4upload.com" in url or es_link_directo:
        await wait_msg.edit("🚀 **Host Detectado:** Iniciando descarga directa...")
        
        # Datos ficticios para pasar a procesar_descarga
        if "mediafire.com" in url: host_name = "Mediafire"
        elif "mp4upload.com" in url: host_name = "MP4Upload"
        else: host_name = "Enlace Directo"
        
        # FIX: Usar Hash de URL para ID estable (Cache)
        import hashlib
        safe_id = hashlib.md5(url.encode()).hexdigest()
        
        temp_data = {
            'id': f"direct_{safe_id}", 
            'titulo': f'Archivo {host_name}',
            'fast_enabled': conf.get('fast_enabled', True)
        }
        
        # Iniciar descarga inmediatamente (bypass menú)
        asyncio.create_task(procesar_descarga(c, cid, url, "Archivo", temp_data, m))
        await wait_msg.delete()
        return

    
    btns = []
    html_links_data = [] 
    info = {}
    yt_dlp_error = None

    # --- MANGA FLOW DETECTOR ---
    if "twisted-brody-manga-flow.vercel.app" in url:
        if "#manga/" not in url:
            return await wait_msg.edit("⚠️ Link de Manga Flow inválido (Falta #manga/ID).")
            
        manga_id = url.split("#manga/")[1].split("?")[0].strip()
        
        # Llamar a la lógica compartida
        await show_manga_menu(c, m, manga_id, wait_msg=wait_msg)
        return

    # --- FUNCIÓN INTERNAL: FALLBACK GALERÍA ---
    async def process_gallery_fallback():
        is_twitter = "twitter.com" in url or "x.com" in url
        is_facebook = any(d in url for d in ["facebook.com", "m.facebook.com", "fb.com", "fb.watch"])
        is_pinterest = "pinterest" in url or "pin.it" in url
        
        if not (is_twitter or is_facebook or is_pinterest):
            return False

        site_name = "X/Twitter"
        if is_facebook: site_name = "Facebook"
        if is_pinterest: site_name = "Pinterest"

        # --- CACHE CHECK (NEW) ---
        import hashlib
        # Generar ID único basado en URL
        url_hash = hashlib.md5(url.encode()).hexdigest()
        cache_id = f"gallery_{url_hash}"
        
        # Intentar recuperar de cache
        cached_data = await get_cached_file(cache_id, "media_ids")
        
        if cached_data:
            print(f"✨ Gallery Cache Hit: {url}")
            try:
                if isinstance(cached_data, list):
                    # Cache es una lista (Album)
                    media_group = []
                    for fid in cached_data:
                        # Asumimos Photo por defecto para galerías, pero podría ser Video
                        # Para simplificar cache de X (matoría fotos), probamos InputMediaPhoto
                        # Si mezclara videos sería más complejo, pero X suele separar.
                        media_group.append(InputMediaPhoto(fid))
                    
                    if media_group:
                        await c.send_media_group(cid, media_group, reply_to_message_id=m.id)
                        await wait_msg.delete()
                        return True
                else:
                    # Cache es un solo string (Single file)
                    # Probamos enviar como foto, si falla, video. Ojo: No sabemos tipo.
                    # Mejor asumir foto si no se especificó.
                    try:
                         await c.send_photo(cid, cached_data, caption=f"✨ {site_name} (Cache)", reply_to_message_id=m.id)
                    except:
                         await c.send_video(cid, cached_data, caption=f"✨ {site_name} (Cache)", reply_to_message_id=m.id)
                    
                    await wait_msg.delete()
                    return True
            except Exception as e:
                print(f"⚠️ Cache gallery failed: {e}")
                # Fallback a descarga normal si falla cache
        
        print(f"🐦 Fallback: Detectado {site_name}. Intentando Gallery-DL...")
        # Update status to let user know we are checking gallery
        try:
            await wait_msg.edit(f"📸 **Buscando imágenes en {site_name}...**")
        except: pass
        
        # Usar rutas absolutas de COOKIE_MAP
        cookie_file = COOKIE_MAP.get('x.com') if is_twitter else (COOKIE_MAP.get('facebook') if is_facebook else None)
        
        try:
            g_files, g_tmp = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    None, lambda: descargar_galeria(url, cookie_file)
                ),
                timeout=50
            )
        except asyncio.TimeoutError:
            print(f"❌ Gallery Timeout for {url}")
            return False
        except Exception as e:
            print(f"❌ Gallery Exec Error: {e}")
            return False
        
        if g_files:
            try:
                # Modificado a petición usuaria: Mensaje directo sin previo aviso de conteo
                txt_status = "⬇️ **Descargando imagen...**" if len(g_files) == 1 else f"⬇️ **Descargando {len(g_files)} imágenes...**"
                await wait_msg.edit(txt_status)
                
                def get_media_item(fpath):
                    is_p_video = fpath.lower().endswith(('.mp4', '.mkv', '.webm', '.mov'))
                    if conf.get('doc_mode'): return InputMediaDocument(fpath)
                    elif is_p_video: return InputMediaVideo(fpath)
                    else: return InputMediaPhoto(fpath)

                # --- LOGICA DE ENVIO Y CAPTURA DE IDs PARA CACHE ---
                sent_ids = []

                if len(g_files) > 1:
                    media_group = [get_media_item(f) for f in g_files[:10]] 
                    sent_msgs = await c.send_media_group(cid, media_group, reply_to_message_id=m.id)
                    
                    from downloader import safe_backup_task
                    
                    # Capturar IDs
                    if sent_msgs:
                        for sm in sent_msgs:
                            asyncio.create_task(safe_backup_task(sm)) # Backup
                            if sm.photo: sent_ids.append(sm.photo.file_id)
                            elif sm.video: sent_ids.append(sm.video.file_id)
                            elif sm.document: sent_ids.append(sm.document.file_id)

                    if len(g_files) > 10: await c.send_message(cid, f"⚠️ Se enviaron los primeros 10 de {len(g_files)} archivos.")
                else:
                    fpath = g_files[0]
                    is_p_video = fpath.lower().endswith(('.mp4', '.mkv', '.webm', '.mov'))
                     
                    cap = ""
                    if conf.get('meta'):
                        if conf.get('doc_mode'): cap = f"📁 {site_name}\n🔗 {url}"
                        elif is_p_video: cap = f"🎬 {site_name}\n🔗 {url}"
                        else: cap = f"📸 {site_name}\n🔗 {url}"

                    s_msg = None
                    if conf.get('doc_mode'): s_msg = await c.send_document(cid, fpath, caption=cap, reply_to_message_id=m.id)
                    elif is_p_video: s_msg = await c.send_video(cid, fpath, caption=cap, reply_to_message_id=m.id)
                    else: s_msg = await c.send_photo(cid, fpath, caption=cap, reply_to_message_id=m.id)
                    
                    if s_msg:
                        from downloader import safe_backup_task
                        asyncio.create_task(safe_backup_task(s_msg)) # Backup
                        
                        if s_msg.photo: sent_ids.append(s_msg.photo.file_id)
                        elif s_msg.video: sent_ids.append(s_msg.video.file_id)
                        elif s_msg.document: sent_ids.append(s_msg.document.file_id)
                        
                        # --- BACKUP FORWARDING ---
                        from downloader import safe_backup_task
                        asyncio.create_task(safe_backup_task(s_msg))

                # --- GUARDAR EN CACHE ---
                if sent_ids:
                    # Si es uno solo, guardamos string. Si son varios, lista.
                    val_to_save = sent_ids[0] if len(sent_ids) == 1 else sent_ids
                    await save_cached_file(cache_id, "media_ids", val_to_save, meta={'url': url, 'site': site_name})
                    print(f"🔥 Gallery Cache Saved: {len(sent_ids)} items")

                await wait_msg.delete()
                return True
            except Exception as e:
                print(f"❌ Error Gallery fallback: {e}")
                return False
            finally:
                if g_tmp and os.path.exists(g_tmp):
                    try: shutil.rmtree(g_tmp)
                    except: pass
        return False

    # -----------------------------------------------------------


    # -----------------------------------------------------------
    # 2. JAV TURBO (Extracción Directa)
    # -----------------------------------------------------------
    jav_domains = ["javxxx", "jav.guru", "missav", "javdb", "savr-", "jable", "avgle"]
    is_jav = any(d in url.lower() for d in jav_domains)

    if is_jav: # Solo si no tenemos ya algo (ej. twitter img)
        await wait_msg.edit("⚡ **Modo JAV Turbo activado**\n🔓 Buscando video real...")
        try:
            # Ejecutamos el extractor ligero
            html_links_data = await asyncio.get_running_loop().run_in_executor(None, lambda: extraer_jav_directo(url))
            
            if html_links_data:
                best_link = html_links_data[0]['url']
                print(f"✅ JAV Turbo: Enlace encontrado: {best_link}")
                
                # --- TRUCO CRÍTICO ---
                # Si encontramos un enlace directo (.m3u8) o un iframe player,
                # REEMPLAZAMOS la url principal para que YT-DLP analice ESO y no la web original.
                # Esto soluciona el "Unsupported URL" en javxxx.me
                if best_link != url:
                    url = best_link
                    
        except Exception as e:
            print(f"⚠️ JAV Turbo Error: {e}")

    # 3. SNIFFER MANUAL (ELIMINADO)
    pass

    # 4. YT-DLP
    async def extraer(target_url, mode="desktop"):
        # 0. MEDIAFIRE / MP4UPLOAD BYPASS
        if "mediafire.com" in target_url or "mp4upload.com" in target_url:
            print(f"📦 Direct Host Detectado (Bypass): {target_url}")
            import hashlib
            safe_id = hashlib.md5(target_url.encode()).hexdigest()
            return {
                'id': f"direct_host_{safe_id}",
                'title': 'Archivo Directo',
                'url': target_url,
                'ext': 'mp4',
                'formats': [],
                'duration': 0
            }
        # HEMOS ACTIVADO LOGS (quiet: False) PARA VER EL ERROR REAL EN CONSOLA
        opts = {'quiet': False, 'verbose': True, 'ignoreerrors': True, 'noplaylist': True}
        
        # Headers por defecto (Desktop)
        # Headers por defecto (Desktop)
        if mode == "desktop":
            # Forzamos User-Agent de Chrome (Actualizado por usuario)
            opts['http_headers'] = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'}
            
            c_file = sel_cookie(target_url)
            if c_file: 
                print(f"🍪 Cookies detectadas: {c_file}")
                opts['cookiefile'] = c_file
            else:
                print("⚠️ NO se detectaron cookies para esta URL.")

        # Headers Móvil Legacy (Para mbasic)
        elif mode == "mobile_legacy":
            opts['http_headers'] = {'User-Agent': 'Mozilla/5.0 (Linux; Android 4.4.2; Nexus 4 Build/KOT49H) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/34.0.1847.114 Mobile Safari/537.36'}
        
        # Twitter/X Fix: Usar UA de Desktop para coincidir con las cookies
        if "twitter.com" in target_url or "x.com" in target_url:
            opts['http_headers'] = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'}

        if "eporner" in target_url: opts['nocheckcertificate'] = True
        
        # Vimeo Fix: Referer
        if "vimeo.com" in target_url:
             opts['http_headers']['Referer'] = target_url

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: yt_dlp.YoutubeDL(opts).extract_info(target_url, download=False))

    try:
        try:
            print(f"⏳ Iniciando extracción YT-DLP para: {url} (User: {cid})")
            # Intento normal
            info = await asyncio.wait_for(extraer(url, mode="desktop"), timeout=60)
            print(f"✅ Extracción finalizada con éxito. Info: {1 if info else 0}")
        except Exception as e:
            err_str = str(e)
            # Reintento Facebook mbasic
            if "facebook" in url and ("Cannot parse" in err_str or "cookies" in err_str or "404" in err_str or "Not Found" in err_str):
                mbasic_url = url.replace("www.facebook.com", "mbasic.facebook.com").replace("video.php", "watch")
                if "mbasic" not in mbasic_url: mbasic_url = mbasic_url.replace("https://facebook.com", "https://mbasic.facebook.com")
                
                print(f"⚠️ FB Falló. Usando mbasic: {mbasic_url}")
                await wait_msg.edit("⚠️ **Usando método alternativo...**")
                info = await extraer(mbasic_url, mode="mobile_legacy")
            else:
                 # 2. Fallback Gallery (Twitter/X Imágenes)
                 if await process_gallery_fallback():
                     return

                 # 3. Fallback: Link Directo
                 if any(x in url for x in ['.m3u8', '.mp4', 'phncdn']):
                    print(f"⚠️ Fallback: Error YT-DLP ignorado por ser Link Directo: {e}")
                    import hashlib
                    safe_id = hashlib.md5(url.encode()).hexdigest()
                    info = {
                        'id': f"direct_{safe_id}",
                        'title': 'Archivo Directo (Fallback)',
                        'url': url,
                        'ext': 'mp4',
                        'formats': [] 
                    }
                    yt_dlp_error = None
                 else:
                    # Si no es nada de lo anterior, lanzamos el error
                    raise e
        except asyncio.TimeoutError:
            print("❌ Timeout en YT-DLP.")
            await wait_msg.edit("❌ **Error: Tiempo de espera agotado.**\nLa página tarda demasiado en responder.")
            return

        # --- FALLBACK: Si info es None ---
        if info is None:
             if await process_gallery_fallback(): return

             if any(x in url for x in ['.m3u8', '.mp4', 'phncdn', 'surrit']): # Added surrit just in case
                 print(f"⚠️ Fallback: YT-DLP devolvió None. Usando Modo Directo.")
                 import hashlib
                 safe_id = hashlib.md5(url.encode()).hexdigest()
                 info = {
                     'id': f"direct_{safe_id}",
                     'title': 'Archivo Directo (Fallback)',
                     'url': url,
                     'ext': 'mp4',
                     'formats': [] 
                 }
        
        if info and 'entries' in info: info = info['entries'][0]
        
        formats = info.get('formats', []) if info else []
        unique_formats = {}
        
        for f in formats:
            w = f.get('width')
            h = f.get('height')
            if not h or not w: continue
            
            res_key = f"{w}x{h}"
            
            # Cálculo de peso forzado
            is_approx = False
            sz = f.get('filesize')
            if not sz:
                sz = f.get('filesize_approx') or 0
                if sz > 0: is_approx = True
            
            if sz == 0:
                tbr = f.get('tbr') or 0
                dur = info.get('duration') or 0
                if tbr > 0 and dur > 0:
                    sz = int((tbr * 1024 * dur) / 8)
                    is_approx = True
            
            # Guardamos si es aproximado
            if res_key not in unique_formats or sz > unique_formats[res_key]['size']:
                unique_formats[res_key] = {'size': sz, 'h': h, 'w': w, 'approx': is_approx}
        
        sorted_fmts = sorted(unique_formats.items(), key=lambda x: x[1]['h'], reverse=True)

        is_direct_hit = False

        # CASO ESPECIAL: Enlace Directo (Ej: .m3u8 único sin lista de formatos)
        if info and not sorted_fmts and info.get('url'):
            is_direct_hit = True
            h = info.get('height') or 720
            w = info.get('width') or 1280
            sz = info.get('filesize') or 0
            
            # Si no hay peso, intentamos estimarlo dinámicamente según resolución
            is_estimated = False
            if sz == 0:
                dur = info.get('duration') or 0
                if dur > 0:
                    is_estimated = True
                    # Bitrate estimado según calidad (KB/s)
                    bitrate = 150 # 480p o menos
                    if h >= 1080: bitrate = 600 # ~5 Mbps
                    elif h >= 720: bitrate = 300 # ~2.5 Mbps
                    
                    sz = int(dur * bitrate * 1024) 

            # Fix: Ensure is_estimated applies too
            sz_text = f"~{format_bytes(sz)}" if is_estimated else format_bytes(sz)
            btns.append([InlineKeyboardButton(f"⚡ Directo {w}x{h} ({sz_text})", callback_data=f"dl|{h}")])
            # Forzamos que 'formats' tenga algo para que downloader sepa qué hacer si se usa lógica de auto
            unique_formats[f"{w}x{h}"] = {'size': sz, 'h': h, 'w': w}
            sorted_fmts = [(f"{w}x{h}", {'size': sz, 'h': h, 'w': w})]

        if not is_direct_hit:
            for res_key, data in sorted_fmts[:8]:
                sz = data['size']
                h = data['h']
                w = data['w']
                is_apx = data.get('approx', False)
                
                sz_str = format_bytes(sz)
                if is_apx: sz_str = f"~{sz_str}"
                
                label = "SD"
                if h >= 2160: label = "4K"
                elif h >= 1440: label = "2K"
                elif h >= 1080: label = "FHD"
                elif h >= 720: label = "HD"
                
                btn_text = f"{w} x {h} ({sz_str}) {label}"
                btns.append([InlineKeyboardButton(btn_text, callback_data=f"dl|{h}")])

        btns.append([InlineKeyboardButton("🎵 Audio MP3", callback_data="dl|mp3")])

    except Exception as e:
        import traceback
        yt_dlp_error = f"{str(e)}\n\n{traceback.format_exc()}"
        print(f"YT-DLP Error Full: {yt_dlp_error}")

    # Agregar botones de JAV Turbo / Sniffer al principio
    if html_links_data:
        for i, data in enumerate(html_links_data):
            size_str = format_bytes(data['size'])
            res_str = data['res']
            icon = "📺" if "m3u8" in data['url'] else "📥"
            btns.insert(0, [InlineKeyboardButton(f"{icon} {res_str} • {size_str}", callback_data=f"dl|html_{i}")])

    btns.append([InlineKeyboardButton("❌ Cancelar", callback_data="cancel")])
    
    # Auto Download
    # Si esta en modo Auto o si el formato predefinido es MP3
    if info and (conf.get('q_auto') or conf.get('fmt') == 'mp3'):
        target_q = None
        
        if conf.get('fmt') == 'mp3':
            target_q = 'mp3'
        
        # FIX: Auto-Quality for JAV / HTML Links
        elif html_links_data:
             if conf.get('q_auto') == 'max': 
                  # Select highest resolution index
                  # html_links_data is sorted? Usually yes. Index 0 is best.
                  target_q = "html_0"
             elif conf.get('q_auto') == 'min':
                  # Select lowest quality
                  target_q = f"html_{len(html_links_data)-1}"

        elif sorted_fmts:
            if conf.get('q_auto') == 'max': target_q = str(sorted_fmts[0][1]['h'])
            elif conf.get('q_auto') == 'min': target_q = str(sorted_fmts[-1][1]['h'])
        
        if target_q:
            temp_data = { 
                'url': url, 
                'id': info.get('id'), 
                'titulo': info.get('title'), 
                'tags': [], 
                'html_links_data': html_links_data,
                'fast_enabled': conf.get('fast_enabled', True) # IMPORTANTE: Pasar estado de Fast
            }
            await wait_msg.delete()
            # Limpiamos antes de auto-descarga
            url_storage.pop(cid, None)
            asyncio.create_task(procesar_descarga(c, cid, url, target_q, temp_data, m))
            return

    # Guardar sesión
    url_storage[cid] = {
        'url': url, 
        'id': info.get('id') if info else None, 
        'titulo': info.get('title', 'Video Detectado') if info else 'Video Detectado',
        'tags': info.get('tags', []) if info else [],
        'html_links_data': html_links_data 
    }

    if not html_links_data and not info:
        await wait_msg.edit(f"❌ **No se encontraron videos.**\n\nError: {str(yt_dlp_error)[:100]}")
        url_storage.pop(cid, None) # Limpiar
        return

    await wait_msg.delete()
    tit = str(info.get('title', 'Resultado Multimedia'))[:50]
    if not info and html_links_data: tit = "Video Encontrado (Extractor)"
    
    texto_msg = f"🎬 **{tit}**"
    if html_links_data: texto_msg += "\n\n⚡ **Enlaces Directos Detectados:**"
    texto_msg += "\n👇 **Selecciona Calidad:**"
    
    # Intentar enviar con Imagen personalizada
    icon_path = os.path.join("icons", "@twistedbrody dowload.png")
    if os.path.exists(icon_path):
        try:
            await m.reply_photo(
                photo=icon_path, 
                caption=texto_msg, 
                reply_markup=InlineKeyboardMarkup(btns), 
                quote=True
            )
        except Exception as e:
            print(f"⚠️ Error enviando foto de menú: {e}")
            # Fallback a texto
            await m.reply(texto_msg, reply_markup=InlineKeyboardMarkup(btns), quote=True, disable_web_page_preview=True)
    else:
        # Fallback si no existe la imagen
        await m.reply(texto_msg, reply_markup=InlineKeyboardMarkup(btns), quote=True, disable_web_page_preview=True)

if __name__ == "__main__":
    from pyrogram import idle
    from pyrogram.types import BotCommand

    from pyrogram.errors import FloodWait

    async def start_bot():
        global BOT_USERNAME
        print("🚀 Iniciando Twisted Brody Bot Pro...")
        
        # FIX: Retry loop para FloodWait en Startup
        while True:
            try:
                await app.start()
                break # Conexión exitosa
            except FloodWait as e:
                print(f"⌛ [FloodWait] Telegram pide esperar {e.value} segundos antes de conectar...")
                await asyncio.sleep(e.value + 5) # Esperar tiempo + buffer
                print(f"🔄 Reintentando conexión...")
            except Exception as e:
                print(f"❌ Error crítico al iniciar app: {e}")
                return # Salir si es otro error

        
        # Obtener username del bot para deep links
        try:
            me = await app.get_me()
            BOT_USERNAME = me.username
            print(f"✅ Bot conectado como @{BOT_USERNAME}")
        except Exception as e:
            print(f"⚠️ Error obteniendo info del bot: {e}")
        
        # Registrar comandos en la API de Telegram
        try:
            await app.set_bot_commands([
                BotCommand("start", "⚙️ Menú Principal"),
                BotCommand("menu", "📖 Guía de Botones"),
                BotCommand("setsudo", "👮‍♂️ Hacer Admin (Solo Creador)"),
                BotCommand("setbackup", "☁️ Backup Channel (Solo Creador)"),
                BotCommand("backup_mangas", "📦 Backup Masivo ZIP (Solo Creador)"),
                BotCommand("warmup", "🔥 Scan Covers (Solo Creador)"),
                BotCommand("id", "🆔 Ver ID del Chat"),
                BotCommand("user", "👤 Ver Perfil de Usuario"),
                BotCommand("cancel", "🛑 Cancelar Descargas")
            ])
            print("✅ Comandos registrados con éxito.")
        except Exception as e:
            print(f"⚠️ Error al registrar comandos: {e}")

        # --- LOAD & VERIFY BOT CONFIG (PERSISTENCE CHECK) ---
        try:
             from firebase_service import get_bot_config
             b_conf = await get_bot_config()
             
             # 1. Recuperar Backup Channel
             bk_id = b_conf.get('backup_channel_id')
             
             # AUTO-FIX: Si no hay backup definido, usar el Hardcoded por el usuario
             if not bk_id:
                 print("⚠️ Backup Config Missing. Auto-Setting to Default...")
                 bk_id = -1003688499156
                 # Persistir inmediatamente
                 await save_bot_config("backup_channel_id", bk_id)
                 print(f"✅ Auto-Fixed Backup ID: {bk_id}")

             if bk_id:
                 try:
                     chat = await app.get_chat(int(bk_id))
                     print(f"✅ Backup Channel Conectado: {chat.title} ({chat.id})")
                 except Exception as e:
                     print(f"⚠️ ERROR BACKUP CHANNEL: El bot no encuentra el canal {bk_id}. Asegúrate de que sea admin.")
             else:
                 print("⚠️ No hay Canal de Respaldo configurado en Firebase.")

        except Exception as e:
             print(f"❌ Error cargando Config Global: {e}")

        # --- PRE-RESOLVE BACKUP CHANNEL (Legacy Env Check) ---
        await pre_resolve_channel()

        # --- FIREBASE SYNC (PERSISTENCIA TOTAL) ---

        # --- FIREBASE SYNC (PERSISTENCIA TOTAL) ---
        try:
            print("🔄 Recueperando memoria de Firebase (Users & Tags)...")
            from firebase_service import load_all_user_configs, load_all_hashtags
            import database
            
            # Cargar configs
            fb_configs = await load_all_user_configs()
            if fb_configs:
                database.user_config.update(fb_configs)
                print(f"✅ Memoria Restaurada: {len(fb_configs)} configuraciones de usuario.")
                
            # Cargar hashtags
            fb_tags = await load_all_hashtags()
            if fb_tags:
                database.hashtag_db.update(fb_tags)
                print(f"✅ Memoria Restaurada: {len(fb_tags)} hashtags.")
                
        except Exception as e_fb:
            print(f"❌ Error restaurando memoria Firebase: {e_fb}")

        print("🤖 Bot Corriendo y Esperando mensajes...")
        await idle()
        await app.stop()

    import asyncio
    app.run(start_bot())