# Extractor Automático de Facturas con IA

Flujo automatizado 100 % en la nube desarrollado en **Python** y **GitHub Actions** que monitorea una carpeta de **Google Drive**, extrae datos fiscales de facturas y recibos (PDF o imágenes) mediante **Google Gemini (Multimodal)** y los registra ordenadamente en **Google Sheets**.

## Funcionalidades Principales
* **Soporte multipágina y multi-factura:** Detecta y separa una o varias facturas dentro de un mismo archivo PDF o imagen.
* **Extracción contable estructurada:** Identifica Fecha, Proveedor, RIF, N.° de Factura, N.° de Control, Monto Exento, Base Imponible, IVA, Total, Moneda y genera un enlace directo (`=HYPERLINK`) al archivo original.
* **Auto-configuración de columnas:** Si la hoja de cálculo está en blanco, genera automáticamente los 12 encabezados (`Fecha` hasta `File_ID`) en su primera ejecución.
* **Validación contable automática:** Verifica que `Monto Exento + Base Imponible + IVA = Total`; si detecta un descuadre, registra una alerta en la pestaña `Avisos_Sistema`.
* **Control anti-duplicados y auto-restauración:** Evita reprocesar archivos ya leídos (`File_ID`), bloquea facturas repetidas por contenido (`RIF + N.° de Factura`) y restaura filas eliminadas por accidente mediante la hoja auxiliar oculta `Control_Archivos`.
* **Filtro anti-basura y manejo de errores:** Descarta documentos que no son facturas, realiza reintentos ante fallos temporales de la API y guarda una bitácora de avisos en `Avisos_Sistema`.
* **Ejecución desatendida (CI/CD):** Corre automáticamente en horario programado mediante **GitHub Actions** o bajo demanda.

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
   * Crea una carpeta `Facturas_Entrada` en Google Drive (copia su `DRIVE_FOLDER_ID` de la URL) y una hoja de cálculo de Google Sheets totalmente en blanco (copia su `SHEET_ID` de la URL).
   * Comparte tanto la carpeta como la hoja con el correo de la Cuenta de Servicio (`...@...iam.gserviceaccount.com`) con permiso de **Editor**.

## Ejecución Automática en la Nube (GitHub Actions)
1. Haz un **Fork** de este repositorio (o súbelo a tu cuenta).
2. Ve a `Settings → Secrets and variables → Actions` y crea estos 4 secretos:
   * `GEMINI_API_KEY`: Tu clave de API de Google AI Studio.
   * `DRIVE_FOLDER_ID`: El ID de tu carpeta `Facturas_Entrada` en Google Drive.
   * `SHEET_ID`: El ID de tu hoja de cálculo en Google Sheets.
   * `GOOGLE_CREDENTIALS_JSON`: El contenido completo del archivo `.json` de tu Cuenta de Servicio (empezando con `{` y terminando con `}`).
3. Ve a la pestaña **Actions**, habilita los workflows si es un fork, sube una factura de prueba a tu carpeta de Drive y pulsa **Extractor de Facturas IA → Run workflow**.

## Ejecución Local (Clonar y Ejecutar)
1. Clona el repositorio e instala las dependencias:
```bash
git clone [https://github.com/LUISPEREZ3103/extractor-facturas-ia.git](https://github.com/LUISPEREZ3103/extractor-facturas-ia.git)
cd extractor-facturas-ia
pip install -r requirements.txt
