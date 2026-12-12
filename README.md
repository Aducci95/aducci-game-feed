# Aducci Game Feed

Portal de noticias de videojuegos que se actualiza solo cada 30 minutos en GitHub, sin necesidad de tener el ordenador encendido.

## Cómo funciona

- `fuentes.json`: lista de medios (nombre, idioma, color, feed RSS) y cuántas noticias coger de cada uno.
- `recoger.py`: lee los feeds y genera `web/noticias.json` (portada) y `web/a/<id>.json` (artículo completo de cada noticia, con imágenes y vídeos). El texto sale del feed si el medio lo incluye; si no, se extrae de la página con trafilatura.
- `clasificar.py`: separa las noticias de videojuegos de las de otros temas (cine y series, música, libros y cómics, tecnología) mirando el titular, las categorías del medio y la URL. Para afinarlo, añade o quita palabras de sus listas.
- `web/`: la página que se ve en el móvil. Al tocar una noticia se lee dentro del portal; las noticias en inglés tienen un botón para traducirlas al español (traductor de Google).
- `.github/workflows/actualizar.yml`: tarea de GitHub que ejecuta `recoger.py` cada 30 min y publica la web. Guarda los artículos ya descargados para no volver a pedirlos.

## Ponerlo en marcha (una sola vez)

1. Crea una cuenta gratis en https://github.com (si no la tienes).
2. Arriba a la derecha: **+ → New repository**. Nombre, por ejemplo, `aducci-game-feed`. Márcalo como **Public** (GitHub Pages gratis lo requiere) y pulsa **Create repository**.
3. En la página del repositorio nuevo pulsa **uploading an existing file** y arrastra **todo el contenido** de esta carpeta (`fuentes.json`, `recoger.py`, `README.md` y las carpetas `web` y `.github`). Pulsa **Commit changes**.
   - Si la carpeta `.github` no se sube: **Add file → Create new file**, escribe como nombre `.github/workflows/actualizar.yml`, pega el contenido de ese archivo y guarda.
4. **Settings → Pages**. En *Build and deployment → Source* elige **GitHub Actions**.
5. Pestaña **Actions → Actualizar noticias → Run workflow**. En 1 o 2 minutos aparece en verde.
6. Tu portal estará en: `https://TU-USUARIO.github.io/aducci-game-feed/`
7. En el móvil, ábrelo y usa **Añadir a pantalla de inicio** para tenerlo como una app.

## Notas

- GitHub puede retrasar unos minutos las tareas programadas.
- Si el repositorio pasa 60 días sin cambios, GitHub pausa la tarea programada; se reactiva desde la pestaña Actions.
