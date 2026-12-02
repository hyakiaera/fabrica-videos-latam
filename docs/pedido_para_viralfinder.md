Agrega estas mejoras a la API de ViralFinder Pro (/viralfinderpro/api/hyakiaera/...). Mantén todo lo que ya funciona igual (ping, clip, clips, clip_id idempotente, publicación inmediata). Usa la misma clave Bearer para todo. Nunca devuelvas tokens de Facebook, Instagram o YouTube en ninguna respuesta.

1) NUEVO: GET /viralfinderpro/api/hyakiaera/stats
   Devuelve las estadísticas de los clips publicados, por red.
   Parámetros opcionales: clip_id (uno solo), days (por defecto 30: clips publicados en los últimos N días).
   Respuesta:
   {"ok": true, "clips": [
     {"clip_id": "fabrica-0160-...", "title": "...", "published_at": "ISO",
      "youtube":   {"video_id": "...", "views": 0, "likes": 0, "comments": 0,
                    "avg_view_duration_s": 0, "avg_view_percentage": 0, "updated_at": "ISO"},
      "facebook":  {"video_id": "...", "views": 0, "reactions": 0, "comments": 0, "shares": 0,
                    "avg_watch_time_s": 0, "reach": 0, "updated_at": "ISO"},
      "instagram": {"media_id": "...", "views": 0, "reach": 0, "likes": 0, "comments": 0,
                    "shares": 0, "saved": 0, "avg_watch_time_s": 0, "updated_at": "ISO"},
      "errors": {"red": "explicación si no se pudo leer"}}]}
   - Instagram: Graph API, insights del media (reels): views, reach, likes, comments, shares, saved, ig_reels_avg_watch_time (ms → s).
   - Facebook: insights del video: total_video_views, total_video_avg_time_watched (ms → s), reach; reacciones, comentarios y compartidos del post.
   - YouTube: videos.list (statistics) para vistas/likes/comentarios. Para avg_view_duration_s y avg_view_percentage usa YouTube Analytics API (reports.query, métricas averageViewDuration y averageViewPercentage); si hace falta, pide también el permiso https://www.googleapis.com/auth/yt-analytics.readonly al conectar YouTube y avísame que tengo que volver a conectar.
   - Usa la versión vigente de la Graph API. Si una métrica ya no existe o la red no la da, pon null en ese campo (no falles todo) y explica en "errors".
   - Guarda las estadísticas en la base de datos. Si las de un clip tienen menos de 6 horas, devuelve las guardadas sin volver a pedirlas a las redes (para no gastar límites ni tiempo). Si tienen más, actualízalas en ese momento.
   - Debe funcionar aunque el servidor estuviera dormido: se despierta con esta llamada y responde; no necesita ningún programador externo.

2) MEJORA a POST /clip (todos los campos nuevos son OPCIONALES; si no vienen, todo sigue como ahora):
   - caption_youtube, caption_facebook, caption_instagram: texto propio para cada red (si viene, se usa en lugar de description + hashtags en esa red).
   - youtube_tags: etiquetas separadas por coma (máx. 15).
   - youtube_category_id: número de categoría de YouTube (ej. 17 deportes, 24 entretenimiento, 25 noticias, 27 educación, 28 ciencia).
   - ai_disclosure=true: en YouTube marcar status.containsSyntheticMedia=true (contenido alterado o sintético) y selfDeclaredMadeForKids=false. Por defecto ponlo en true.
   - thumbnail: imagen .jpg opcional; úsala como miniatura en YouTube (thumbnails.set; si el canal no lo permite, ignora sin fallar) y como portada del Reel en Instagram.
   - En Facebook e Instagram publica los videos verticales como Reels; en Instagram con share_to_feed=true.

3) MEJORA a las respuestas de POST /clip y GET /clips:
   - En "results" por red, siempre: ok, el id del video/post, el link y, si falló, "error" con el mensaje real de la red y "code".
   - GET /clips acepta ?since=fecha ISO y ?limit=N.

4) Prueba todo con un clip de prueba en modo desarrollo antes de cambiar producción, y dime qué métricas sí devolvió cada red.
