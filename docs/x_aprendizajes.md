# X @Huntzenn: lo que funciona y lo que no

Lo actualiza cada día la tarea de Claude de los tweets originales, con los datos de la analítica de X. Arriba lo más
reciente. Cada entrada: fecha, qué se ha visto (con cifras) y qué se cambia a partir de ahí.

## Cola programada

(Tweets originales que esperan en Buffer: día, hora y primera línea. Se quitan cuando ya han salido.)

- Mar 08/12 09:38 · Antes de pagar un error demasiado bonito, mirad siempre tres cosas 👀 (cuándo desconfiar, formato con emoji por punto, sin enlace)
- Mar 08/12 20:13 · Pregunta para los que revendéis👇🏼 (encuesta con opciones con emoji, sin enlace)
- Mié 09/12 09:22 · La semana pasada saltaron 130 errores de precio en Caza Errores📈 (cifras del canal, con enlace y banner en GIF)
- Mié 09/12 20:41 · Si pilláis ropa de marca en un error para revenderla en Vinted, esto es lo que marca la diferencia👇🏼 (cómo revender, sin enlace)
- Jue 10/12 09:53 · En los errores de precio la regla es comprar primero y pensar después⚡ (con enlace y banner en GIF)
- Jue 10/12 20:37 · De 120,54€ a 10,65€ un casco de esquí Black Crevice🎿 (errores que han volado + criterio de reventa, con la tarjeta del canal y CTA a Caza Errores)
- Falta: viernes 11/12 en adelante.
- 07/12 noche (Enrique): borrados en Buffer los del 08/12 09:38 y 09/12 09:22, que hablaban del ASUS, y el del
  09/12 20:41, que llevaba dos puntos. En su lugar van las versiones reescritas de arriba, a las mismas horas.
  Desde el 08/12 se edita o borra con el conector de Buffer (edit_post / delete_post). Ya toda la cola va con el
  formato nuevo (editados con el conector el 08/12 20:13 y el 10/12 09:53).
- 08/12 madrugada (Enrique): rehechos otra vez en Buffer el 08/12 09:38, 09/12 09:22, 09/12 20:41 y 10/12 20:37
  con el formato nuevo (emoji delante de cada cosa, línea en blanco entre ellas, cierre en una frase).

## 08/12/2026 (madrugada) · perfil

- Nuevo tweet fijado (00:49, https://x.com/Huntzenn/status/2130087317993894396): los 4 errores del lunes 07/12
  (Kärcher, casco, placa MSI, Fellowes) con un GIF 16:9 hecho con tarjeta_x.py (columnas, línea del resumen
  semanal) y CTA. Antes se borraron dos versiones: la de las 00:37 (vídeo y collage de tarjetas) y la de las 00:44
  (GIF cuadrado en lista). Enrique quiere 16:9, en columnas y con el branding del resumen. Sustituye al banner
  fijado del 07/12 (255 impresiones, 6 clics). Medirlo frente a ese.
- Categoría del perfil cambiada de «Social Media Influencer» a «Shopping & Retail». Nombre y bio los lleva Enrique
  (no tocarlos).

## 07/12/2026 (noche) · primeros clics medidos

Visto (X, últimos 7 días y analítica de cada post):
- 21,9K impresiones (+327%), engagement 0,6%, 135 interacciones, 114 visitas al perfil. Solo el lunes 07/12 hizo
  ~14K impresiones y fue el mejor día de seguidores nuevos de la semana (~29).
- Lo que ha tirado de todo son dos errores automáticos con GIF, de producto conocido y sin hashtag de categoría:
  cortabordes Kärcher -89% (149,95€ ➡️ 16,33€) con 4.163 impresiones, 1.092 interacciones y 634 clics al enlace,
  y casco de esquí Black Crevice -91% (120,54€ ➡️ 10,65€) con 2.572 impresiones, 751 interacciones y 428 clics.
- Los errores de ropa de marca (Tommy, Calvin Klein, la mayoría del canal) se quedan en 120-290 impresiones y casi 0
  interacciones. El snorkel de 12€ a 3,17€, 45.
- Tweet original del ASUS ROG de 2.499€ a 80€ con la tarjeta de la semana y enlace (11:04): 1.002 impresiones,
  117 interacciones, 40 clics, 22 visitas al perfil y 1 respuesta. El banner de las 0:04 (255 impresiones, 6 clics)
  queda muy por detrás.
- El de Hacienda (20:47) llevaba 209 impresiones y 3 interacciones a las 2 h, sin respuestas. Tema caliente el
  finde, pero ya frío el lunes por la noche.
- Sector: @kevincrestt está bloqueado desde @Huntzenn (no se le puede responder). Sus posts de Pokémon siguen
  haciendo 1,7K-8,3K. @fliphunters tiene 0 posts. @Andaquebueno (9-23 visualizaciones) y @BlogdeOfertas (105-126)
  siguen sin tracción. La conversación con tirón va por otro lado (Klarna en Wallapop, 13,5K; un iPhone falso
  vendido en Gran Vía, 66K; reventa de entradas de Marc Márquez; Bandai vendiendo más caro que Amazon, 13,9K).
  En tendencias de España, nada de consumo.

Qué cambio:
- En los originales, gancho con los errores que de verdad se han movido (producto conocido, -85% o más, de
  temporada) y criterio de por qué se revenden. Ya va así el del jueves 10/12 20:37.
- No dar más peso a la ropa de marca en los originales aunque sea lo que más sale en el canal.
- Mejor tweet original con imagen o tarjeta, dato en la primera línea y enlace (40 clics) que banner suelto (6).
- Respuestas: menos a cuentas de ofertas sin conversación y más a hilos de consumo con miles de visualizaciones
  (estafas, financiar coleccionables, reediciones que hunden la reventa), siempre aportando un dato o un criterio.
- Mañana: medir el de Hacienda a 24 h, el del 08/12 por la mañana y si el Kärcher sigue sumando clics.
- Cuentas a vigilar añadidas: @Fate_Investor y @POKESTOCK_ES (coleccionismo y reventa, buena conversación).

## 07/12/2026 · primera revisión con analítica

Visto (X, últimos 7 días):
- 8,8K impresiones (+71%), pero engagement del 0,5% (-36%): 45 interacciones, 2 me gusta, 4 respuestas, 37 visitas
  al perfil. La cuenta se ve más, pero casi nadie interactúa.
- Los errores automáticos se mueven entre 40 y 420 impresiones y 0 interacciones. El mejor: cortabordes Kärcher
  -89% (149,95€ ➡️ 16,33€) con 424; luego un chollo -41% (290) y el #MEGAERRORDEPRECIO de 81,09€ a 3€ (220).
  El precio grande y redondo en la primera línea tira más que el resto del formato.
- Banners de unirse al canal: flojos (38 el de hoy a las 0:04; 108-151 los de la YSL). El tweet original de la
  YSL con el dato en la primera línea («De 48,95€ a 1€ 🚨», 189) superó a las tres variantes de banner.
- Sector: @kevincrestt saca miles de visualizaciones con preguntas a la comunidad («pokexpertos, ¿vale la
  pena?», 7,9K y 10 respuestas) y avisa siempre de si es vendedor externo. @fliphunters (38 seguidores) lo
  automatiza Kevin. @Andaquebueno y @BlogdeOfertas publican plantillas sin conversación.
- Conversación de consumo del finde: «Hacienda te persigue por vender en Wallapop» (@manolobarranco 29K
  visualizaciones, 4,3K me gusta; @EduFrende 10,6K con la explicación). En tendencias de España no hay nada de
  consumo (puente: fútbol, GH VIP, Constitución).
- Datos del canal (7 días): 130 errores, 48 de ropa de marca (34 Tommy Hilfiger/Tommy Jeans), ROI estimado
  mediano +107%; Caza Chollos, 329 chollos.

Qué cambio:
- Más tweets con el dato en la primera línea (antes ➡️ después) y con criterio («cuándo desconfiar»), menos
  «únete al canal» a secas.
- Una pregunta a la comunidad cada 2-3 días para levantar respuestas (lo que mejor le funciona a Kevin).
- Actualidad de consumo (Hacienda, DAC7) explicada en corto y sin asesorar.
- Mañana: comprobar cómo rinden el de Hacienda (20:47) y el del ASUS frente a los banners.
- Cuentas a vigilar añadidas: @chollistas, @ChollitosAmazon (poca tracción) y @EduFrende (fiscalidad de reventa).

## 07/12/2026 · punto de partida

- El hilo fijado del 9 nov (apagón y kit de 72 horas) lleva 97K visualizaciones y 303 me gusta: el gancho de
  actualidad más la solución práctica funciona muy bien.
- Desde hoy salen solos en X los errores de Caza Errores (test A/B con y sin GIF), un banner al día y el resumen
  del domingo.
