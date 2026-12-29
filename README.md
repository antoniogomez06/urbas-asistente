# Asistente para vecinos

Un chat para una comunidad de vecinos. Responde a preguntas sobre las normas y enseña el artículo en el que se basa. También mira qué pistas hay libres y prepara la reserva, pero no la hace hasta que el vecino pulsa «Confirmar».

Acompaña a [Urbas](https://github.com/antoniogomez06/urbas), mi aplicación de reservas para urbanizaciones. Tiene su propia base de datos para poder probarlo por separado.

![El asistente responde y marca el artículo en el reglamento](docs/captura.webp)

## Probarlo

Hace falta Docker.

```bash
docker compose up --build
```

Se abre en <http://localhost:8000>. La primera vez tarda unos minutos, porque descarga el modelo que busca en las normas (1,2 GB).

Así, sin nada más, busca el artículo pero no redacta. Para que converse necesita un modelo de lenguaje. Copia `.env.example` como `.env` y elige uno:

- **[Ollama](https://ollama.com)**, gratis y en tu ordenador. El modelo recomendado ocupa 4,7 GB.
- **Gemini**, con la clave gratuita de Google AI Studio. En el plan gratuito Google puede usar lo que se escribe para mejorar sus productos, así que mejor sin datos personales.
- Cualquier otro que admita el formato de OpenAI.

## Cómo funciona

```mermaid
flowchart TD
  V[El vecino pregunta] --> B[Se buscan los artículos que más se parecen]
  B --> M[Modelo de lenguaje]
  M <-->|ver_huecos, buscar_normas| D[(Base de datos)]
  M -->|proponer_reserva| P[Propuesta pendiente]
  M --> C[Se comprueban las citas]
  C --> T[Respuesta]
  P --> T
  T -->|el vecino pulsa Confirmar| H[Reserva hecha]
```

1. **El reglamento se parte por artículos** y cada uno se convierte en un vector, una lista de números que representa lo que significa. Se guardan en PostgreSQL con pgvector.
2. **Con cada pregunta se buscan los cuatro artículos más parecidos** y se le dan al modelo, junto a las reservas pendientes de ese vecino.
3. **El modelo responde o pide una [herramienta](asistente/tools.py)**: ver qué hay libre, proponer una reserva o una cancelación, o volver a buscar con otras palabras. No tiene acceso a la base de datos. El código ejecuta lo que pide y le devuelve el resultado, o el error, para que rectifique.
4. **Se revisa la respuesta.** Si cita un artículo que no ha visto, esa cita se quita: se la ha inventado.

## Decisiones

**El modelo no puede reservar.** Lo más que puede hacer es dejar una propuesta. Reserva el botón, que llama a otra dirección y vuelve a comprobarlo todo. Así, aunque alguien le convenza de que «tiene permiso», no pasa nada. Es más seguro que pedírselo por favor en las instrucciones.

**Buscar solo por significado.** Lo que se suele recomendar es combinarlo con una búsqueda por palabras, y así era la primera versión. Al medirlo salía peor. Con 40 preguntas escritas como las haría un vecino:

| Búsqueda | Modelo | El artículo sale el primero | Sale entre los cuatro primeros |
| --- | --- | ---: | ---: |
| Por palabras | | 32 % | 55 % |
| Por significado | multilingual MiniLM | 65 % | 90 % |
| Por significado | multilingual MPNet | 60 % | 90 % |
| Por significado | Jina v2 español | 78 % | 92 % |
| **Por significado** | **EmbeddingGemma 300M** | **80 %** | **98 %** |
| Las dos juntas | EmbeddingGemma 300M | 62 % | 90 % |

Tiene sentido: nadie escribe «punto de carga», escribe «me he comprado un Tesla». Son pocas preguntas y están inventadas, así que las diferencias pequeñas no dicen mucho. La de combinar o no combinar sí es clara. Se repite con `python -m evaluacion.buscar`.

**Buscar no lo decide el modelo.** En la primera versión era él quien pedía los artículos. Los modelos pequeños se lo saltaban y contestaban de memoria: Qwen 3 de 4B acertaba 4 de 10. Dándoselos siempre, 6.

**Las fechas se le dan hechas.** Los modelos fallan al calcular qué día cae «el sábado que viene», así que en las instrucciones va un calendario de dos semanas.

**Sin LangChain ni similares.** El bucle del agente son [unas cien líneas](asistente/agent.py) y las llamadas al modelo, HTTP normal. Es menos código que aprender y se ve qué hace en cada paso.

**Si el modelo falla, el chat sigue sirviendo.** Sin cuota o sin conexión, responde con los artículos que encuentra.

## Pruebas

Los tests no llaman a ningún modelo: usan uno que sigue un guion. Son rápidos y siempre dan lo mismo.

```bash
docker compose up -d db
docker compose exec db createdb -U asistente asistente_test
uv run pytest
```

Aparte hay una evaluación con modelos de verdad: diez conversaciones en las que se comprueba que cita el artículo, que da el dato correcto, que reconoce lo que no sabe y que nunca dice haber reservado. Con modelos que caben en un portátil, sin tarjeta gráfica:

| Modelo | Bien | Tarda en contestar |
| --- | ---: | --- |
| Qwen 2.5 de 3B | 3 de 10 | unos 10 s |
| Qwen 3 de 4B | 6 de 10 | unos 20 s |
| **Qwen 2.5 de 7B** | **8 de 10** | unos 25 s |

Los dos fallos del de 7B son de lectura. La norma dice «cuatro invitados, y dos los fines de semana de julio y agosto», y él contesta cuatro. Por eso la pantalla enseña siempre el artículo entero al lado de la respuesta. Con un modelo grande todavía no está medido. Para hacerlo, con uno configurado en `.env`:

```bash
uv run python -m evaluacion.conversar
```

## Qué le falta

- Usar la sesión de Urbas. Ahora cada navegador cuenta como un vecino distinto.
- Subir el reglamento desde la web. Ahora es un archivo de texto en [`normas/`](normas/los-almendros.md).
- Probarlo con preguntas de vecinos de verdad.

La tipografía es [Atkinson Hyperlegible](https://www.brailleinstitute.org/freefont/), pensada para gente con poca vista, con licencia SIL OFL.
