# Extractor Automático de Facturas con IA

Flujo automatizado 100 % en la nube desarrollado en **Python** y **GitHub Actions** que monitorea una carpeta de **Google Drive**, extrae datos fiscales de facturas y recibos (PDF o imágenes) mediante **Google Gemini (Multimodal)** y los registra ordenadamente en **Google Sheets**[cite: 7].

## Funcionalidades Principales
* **Soporte multipágina y multi-factura:** Detecta y separa una o varias facturas dentro de un mismo archivo PDF o imagen.
* **Extracción contable estructurada:** Identifica Fecha, Proveedor, RIF, N.° de Factura, N.° de Control, Monto Exento, Base Imponible, IVA, Total, Moneda y genera un enlace directo (`=HYPERLINK`) al archivo original.
* **Validación contable automática:** Verifica que `Monto Exento + Base Imponible + IVA = Total`; si detecta un descuadre, registra una alerta en la pestaña `Avisos_Sistema`.
* **Control anti-duplicados y auto-restauración:** Evita reprocesar archivos ya leídos (`File_ID`), bloquea facturas repetidas por contenido (`RIF + N.° de Factura`) y restaura filas eliminadas por accidente mediante la hoja auxiliar oculta `Control_Archivos`.
* **Filtro anti-basura y manejo de errores:** Descarta documentos que no son facturas, realiza reintentos ante fallos temporales de la API y guarda una bitácora de avisos en `Avisos_Sistema`.
* **Ejecución desatendida (CI/CD):** Corre automáticamente en horario programado mediante **GitHub Actions** o bajo demanda[cite: 7].

## Tecnologías Utilizadas
* **Python 3.11** (`google-genai`, `google-api-python-client`, `google-auth`, `gspread`)
* **Google Gemini API** (procesamiento multimodal de documentos con `gemini-3.5-flash-lite`)
* **Google Drive API & Google Sheets API** (autenticación mediante Cuenta de Servicio)
* **GitHub Actions** (orquestación y ejecución programada en la nube)

## Preparación del Entorno (Google Cloud, Drive y Sheets)
1. **Google Cloud Console:**
   * Crea o selecciona un proyecto y habilita **Google Drive API** y **Google Sheets API**.
   * Ve a **IAM y administración → Cuentas de servicio**, crea una cuenta de servicio y descarga su clave en formato `.json`.
2. **Google AI Studio:**
   * Genera tu clave gratuita de API (`GEMINI_API_KEY`).
3. **Google Drive y Google Sheets:**
   * Crea una carpeta `Facturas_Entrada` (copia su `DRIVE_FOLDER_ID` de la URL) y una hoja de cálculo de Google Sheets totalmente en blanco (copia su `SHEET_ID` de la URL). *(El script creará automáticamente los 12 encabezados de la fila 1 en su primera ejecución)*.
   * Comparte tanto la carpeta como la hoja con el correo de la Cuenta de Servicio (`...@...iam.gserviceaccount.com`) con permiso de **Editor**[cite: 5].

## Ejecución Local (Clonar y Ejecutar)
1. Clona el repositorio e instala las dependencias:
```bash
git clone [https://github.com/LUISPEREZ3103/extractor-facturas-ia.git](https://github.com/LUISPEREZ3103/extractor-facturas-ia.git)
cd extractor-facturas-ia
pip install -r requirements.txt
