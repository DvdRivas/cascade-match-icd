# cascade-match-icd

Recuperación híbrida y selección semántica basada en LLM para normalizar diagnósticos clínicos a ICD-10 e ICD-11, con etiquetas de referencia adjudicadas por médicos y evaluación mediante corridas repetidas.

Este repositorio contiene la implementación, las etiquetas de referencia, las predicciones archivadas y los resultados estadísticos de la evaluación de cascade-match descrita en un manuscrito en preparación para su sometimiento a *Machine Learning and Knowledge Extraction* (MAKE, MDPI).

**Estado:** versión preliminar. La etiqueta de release y el DOI específico de la versión se incorporarán una vez que los autores aprueben el paquete de reproducibilidad.

## Alcance del estudio

El estudio evalúa la normalización de diagnósticos clínicos conocidos a ICD-10 e ICD-11, no la generación de diagnósticos diferenciales. La unidad de normalización es una condición focal principal identificable. La etiología y el contexto clínico se conservan cuando son pertinentes, pero no se codifican por separado salvo cuando definen la condición focal. Cada método devuelve un código o se abstiene (`NA`).

## Diseño del estudio

| Componente | Descripción |
| --- | --- |
| Casos de evaluación | 238 casos clínicos del *New England Journal of Medicine* (NEJM): 118 CPC, 114 ICM y 6 CPS |
| Ejemplos few-shot | 18 casos utilizados en el prompt de identificación de enfermedades de MedGemma |
| Entrada diagnóstica | `diagnosis_en`: diagnóstico principal, etiología y contexto del paciente según la fuente |
| Etiquetas de referencia | Un código ICD-10 y uno ICD-11 por caso de evaluación, asignados independientemente por médicos y adjudicados cuando hubo desacuerdos |
| Métodos | `baseline-claude` y `cascade-match` |
| Diseño experimental | 2 métodos × 2 clasificaciones × 10 corridas = 40 archivos de corridas |
| Registros de evaluación | 238 casos × 40 corridas = 9,520 predicciones archivadas |

El [manifiesto de casos](data/case_manifest.csv) documenta los 18 ejemplos few-shot y los 238 casos de evaluación, con sus identificadores NEJM, tipos de artículos y URL de origen. Las etiquetas de referencia adjudicadas se almacenan en [`ground_truth.xlsx`](ground_truth.xlsx). Los resultados se calcularon a partir de las predicciones archivadas, sin nuevas inferencias.

## Métodos

### Cascade-match

Cascade-match combina MedGemma 27B con recuperación terminológica y selección semántica. Sus pasos principales son:

1. **Identificación de la enfermedad:** MedGemma identifica la condición focal (`core_diagnosis`).
2. **Recuperación en Orphanet:** coincidencia exacta y difusa en los alineamientos ICD. Las coincidencias difusas se validan mediante el LLM; los mapeos ambiguos se resuelven mediante desambiguación semántica.
3. **Recuperación en el catálogo ICD:** si la etapa de Orphanet no resuelve el caso, se recuperan candidatos del catálogo ICD correspondiente y se evalúan mediante el LLM.
4. **Salida:** devolver el código seleccionado o `NA` cuando no se acepta ningún candidato.

Los recursos terminológicos son los alineamientos de Orphanet del 23 de junio de 2026, WHO ICD-10 ClaML 2019 y la API WHO ICD-11 MMS 2024-01 (versión v2 de la API). El umbral de coincidencia difusa es `token_sort_ratio >= 85`; la recuperación en catálogos utiliza hasta 10 candidatos ICD-10 o 5 candidatos de búsqueda ICD-11 por consulta.

MedGemma se ejecuta localmente mediante LM Studio con `medgemma-27b-it` (GGUF Q4_K_XL), temperatura 0 y semilla solicitada 42. Las cachés por diagnóstico se vacían al inicio de cada corrida para evitar la reutilización de predicciones mediante dichas cachés. Esto no garantiza independencia estadística ni determinismo.

### Línea base (Claude)

Claude Opus 5 se evaluó mediante Claude Web con el nivel de razonamiento *high*. El prompt solicitaba un código o `NA` empleando únicamente conocimiento interno, sin herramientas externas. Cada corrida utilizó un nuevo chat en modo incógnito con el CSV completo adjunto.

El CSV de entrada incluyó `core_diagnosis` generado por MedGemma. No pudo verificarse si Claude utilizó ese campo. La comparación evalúa el desempeño global de ambos sistemas; no aísla el efecto de la recuperación terminológica.

Los detalles de implementación se documentan en [`prompts/`](prompts/), [`environment/model_config.json`](environment/model_config.json) y [`resources/resource_manifest.csv`](resources/resource_manifest.csv).

## Regla de concordancia y métricas de evaluación

Las predicciones se comparan con las referencias adjudicadas mediante la regla determinista implementada en [`lib/ground_truth.py`](lib/ground_truth.py):

- Eliminar espacios externos, convertir las cadenas de códigos a mayúsculas y conservar el segmento anterior al primer punto (o la cadena completa si no existe punto).
- Comparar la predicción normalizada con la referencia normalizada. Por ejemplo, `C22.0` se compara como `C22`.
- Considerar `NA` una abstención y un fallo end-to-end.

Esta es una regla operacional de normalización de cadenas para el estudio, no un parser general de ICD ni una validación completa de la sintaxis de codificación ICD. La consulta del título oficial es descriptiva y no determina la concordancia. La referencia médica se comprobó mediante las tablas de conversión WHO de la release 2026-01; el pipeline de recuperación ICD-11 utiliza MMS 2024-01.

| Métrica | Definición |
| --- | --- |
| Cobertura (coverage) | Número de códigos emitidos / número de registros de evaluación |
| Precisión selectiva (selective accuracy) | Número de códigos concordantes / número de códigos emitidos |
| Precisión end-to-end (end-to-end accuracy) | Número de códigos concordantes / número de registros de evaluación |

La precisión end-to-end es igual al producto de la cobertura por la precisión selectiva cuando se emite al menos un código. Las abstenciones permanecen en los denominadores de la cobertura y de la precisión end-to-end.

## Análisis estadístico

El análisis compara cuatro pares: baseline frente a cascade-match para ICD-10 e ICD-11, e ICD-10 frente a ICD-11 dentro de cada método. Las comparaciones emplean resultados binarios pareados de cobertura y concordancia end-to-end sobre los mismos casos clínicos.

- Pruebas exactas de McNemar para corridas con el mismo índice, con ajuste de Holm entre los cuatro contrastes dentro de cada corrida y por separado para cada criterio (80 pruebas en total).
- Intervalos de confianza del 95 % mediante bootstrap percentil pareado, con 500,000 réplicas y semillas fijas.
- Agregación por mayoría de los resultados binarios de cobertura y concordancia, por separado, para cada caso a lo largo de las diez corridas (8 pruebas). Los empates se consideran fallos. No se realiza una votación para seleccionar un código ICD.
- Cuadrícula descriptiva de los 10 × 10 emparejamientos de corridas para cada uno de los cuatro contrastes (400 emparejamientos de corridas).

La implementación estadística se encuentra en [`mcnemar_paired.py`](mcnemar_paired.py), que lee los veredictos y las predicciones archivados. El reporte Excel se genera mediante [`build_mcnemar_excel.py`](build_mcnemar_excel.py).

## Resultados

Las siguientes métricas se calculan de forma agregada sobre las diez corridas de cada configuración experimental (238 casos únicos; 2,380 registros de evaluación por configuración).

| Método | Clasificación | Cobertura (%) | Precisión selectiva (%) | Precisión end-to-end (%) |
| --- | --- | ---: | ---: | ---: |
| Baseline | ICD-10 | 99.66 | 79.60 | 79.33 |
| Cascade-match | ICD-10 | 82.98 | 89.47 | 74.24 |
| Baseline | ICD-11 | 51.01 | 62.85 | 32.06 |
| Cascade-match | ICD-11 | 90.71 | 97.04 | 88.03 |

La precisión selectiva agregada divide el total de asignaciones concordantes entre el total de códigos emitidos en las diez corridas. Puede diferir de la media no ponderada por corrida. La tabla es descriptiva; los resultados estadísticos pareados se proporcionan por separado.

Resultados completos: [`mcnemar_four_comparisons.xlsx`](mcnemar_four_comparisons.xlsx) y [`mcnemar_out/`](mcnemar_out/).

## Estructura del repositorio

```text
cascade-match-icd/
├── README.md
├── LICENSE
├── requirements.txt
├── ground_truth.xlsx
├── baseline-claude/
│   ├── icd10/                 # corridas archivadas y lookup
│   └── icd11/                 # corridas archivadas
├── cascade-match/
│   ├── icd10/                 # inferencia, lookup y corridas archivadas
│   └── icd11/                 # inferencia, lookup y corridas archivadas
├── lib/                       # utilidades compartidas y concordancia
├── mcnemar_paired.py           # análisis estadístico
├── build_mcnemar_excel.py      # generación del reporte Excel
├── mcnemar_out/                # resultados estadísticos archivados
├── mcnemar_four_comparisons.xlsx
├── data/                      # manifiesto y notas sobre los datos
├── prompts/                   # prompts utilizados por ambos métodos
├── resources/                 # manifiesto de recursos terminológicos
├── environment/               # configuración de modelos y ejecución
├── figures/                   # figuras del manuscrito (incorporación prevista)
│   ├── figure_1.png            # preprocesamiento
│   ├── figure_2.png            # asignación de códigos ICD (cascade-match)
│   └── figure_3.png            # lookup inverso y evaluación
└── docs/                      # guía de reproducción y diccionario de datos
```

El directorio `figures/` está previsto para las tres figuras definitivas del manuscrito. Los nombres anteriores son propuestos; antes de la release se actualizará el árbol para que coincida con los archivos reales.

Los archivos de corridas se encuentran en los directorios correspondientes a cada método y clasificación. Mantener `ground_truth.xlsx` en la raíz del repositorio, dado que el módulo de concordancia utiliza estas rutas relativas.

## Inicio rápido: reproducir los resultados estadísticos

Utilizar Python 3.13. Desde un nuevo clon o una copia de trabajo del repositorio:

```bash
git clone https://github.com/DvdRivas/cascade-match-icd.git
cd cascade-match-icd
python -m venv .venv
```

Activar el entorno virtual (Linux/macOS: `source .venv/bin/activate`; Windows PowerShell: `.\.venv\Scripts\Activate.ps1`). Después ejecutar:

```bash
pip install -r requirements.txt
python mcnemar_paired.py
python build_mcnemar_excel.py
```

Estos scripts regeneran `mcnemar_out/` y `mcnemar_four_comparisons.xlsx` a partir de las corridas archivadas. Sobrescriben sus salidas; conservar una copia intacta de los resultados originales para compararlos. El recálculo estadístico no requiere LLM, GPU ni credenciales de la API WHO.

Consultar [`docs/reproduction.md`](docs/reproduction.md) para instrucciones detalladas y [`docs/data_dictionary.md`](docs/data_dictionary.md) para las definiciones de campos.

## Reproducibilidad y limitaciones

Se distinguen dos niveles de reproducibilidad:

- **Recálculo a partir de las predicciones archivadas:** los scripts leen los veredictos `consistency` almacenados. Los conteos y las pruebas exactas de McNemar pueden recalcularse a partir de estos datos; la reproducción numérica de los intervalos bootstrap depende también de las versiones del software, las semillas y la implementación. La comprobación de la etapa de concordancia requiere recalcular los veredictos frente a `ground_truth.xlsx` utilizando `lib/ground_truth.py`.
- **Nuevas inferencias:** volver a ejecutar cascade-match requiere MedGemma, LM Studio, los recursos terminológicos y credenciales de la API WHO para ICD-11. No se garantizan salidas idénticas. El baseline se ejecutó mediante Claude Web; las conversaciones originales no se archivaron y la misma versión del modelo podría no estar disponible. Una nueva corrida del baseline constituiría un nuevo experimento.

En esta etapa preliminar, el procedimiento de lookup del baseline ICD-11 documentado en la guía de reproducción aún debe completarse o corregirse antes de que pueda ejecutarse tal como está descrito.

## Disponibilidad de datos y licencias

El repositorio incluye el manifiesto de casos, las etiquetas ICD de referencia adjudicadas, las corridas archivadas y los resultados estadísticos. Los resúmenes clínicos y las descripciones diagnósticas fueron elaborados por los autores a partir de publicaciones de NEJM, cada una referenciada individualmente mediante su URL de DOI en [`data/case_manifest.csv`](data/case_manifest.csv). El manifiesto documenta los 238 casos de evaluación y los 18 ejemplos few-shot.

Se ha solicitado a NEJM una aclaración sobre las condiciones aplicables al uso en investigación académica y a la distribución pública de los materiales derivados. La respuesta está pendiente. La release definitiva y el depósito en Zenodo incluirán únicamente materiales cuya distribución sea compatible con los derechos y términos aplicables. Esta versión preliminar no concede permisos de reutilización de contenidos de terceros.

Los recursos terminológicos de Orphanet y WHO están sujetos a sus respectivos términos y no se redistribuyen con el código. Sus versiones y fuentes se documentan en [`resources/resource_manifest.csv`](resources/resource_manifest.csv).

## Citación

El manuscrito y el paquete de reproducibilidad se encuentran en preparación. Hasta disponer de una release versionada, identificar el repositorio y el commit exacto al referirse al software. Se prevé incorporar una cita formal y un DOI específico de la versión aprobada mediante Zenodo.

## Licencia

La licencia MIT se aplica exclusivamente al código fuente desarrollado para este proyecto (véase [`LICENSE`](LICENSE)). Los resúmenes clínicos y las descripciones diagnósticas fueron elaborados por los autores a partir de publicaciones de NEJM, cuyas referencias individuales se proporcionan en [`data/case_manifest.csv`](data/case_manifest.csv). La licencia MIT no se extiende a las publicaciones originales ni a los recursos de terceros, que están sujetos a sus respectivas condiciones de uso, ni autoriza la reutilización de los datos clínicos.
