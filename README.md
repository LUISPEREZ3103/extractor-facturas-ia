# Extractor Automático de Facturas con IA

Flujo automatizado 100 % en la nube desarrollado en **Python** y **GitHub Actions** que monitorea una carpeta de **Google Drive**, extrae datos fiscales de facturas y recibos (PDF o imágenes) mediante **Google Gemini (Multimodal)** y los registra ordenadamente en **Google Sheets**.

## Funcionalidades Principales
* **Soporte multipágina y multi-factura:** Detecta y separa una o varias facturas dentro de un mismo archivo PDF o imagen.
* **Extracción contable estructurada:** Identifica Fecha, Proveedor, RIF, N.° de Factura, N.° de Control, Monto Exento, Base Imponible, IVA, Total, Moneda y genera un enlace directo (`=HYPERLINK`) al archivo original.
* **Validación contable automática:** Verifica que `Monto Exento + Base Imponible + IVA = Total`; si detecta un descuadre, registra una alerta en la pestaña `Avisos_Sistema`.
* **Control anti-duplicados y auto-restauración:** Evita reprocesar archivos ya leídos (`File_ID`), bloquea facturas repetidas por contenido (`RIF + N.° de Factura`) y restaura filas eliminadas por accidente.
* **Filtro anti-basura y manejo de errores:** Descarta documentos que no son facturas, realiza reintentos ante fallos temporales de la API y guarda una bitácora de avisos en `Avisos_Sistema`.
* **Ejecución desatendida (CI/CD):** Corre automáticamente en horario programado mediante **GitHub Actions** o bajo demanda.

## Tecnologías Utilizadas
* **Python 3.11** (`google-genai`, `google-api-python-client`, `google-auth`, `gspread`)
* **Google Gemini API** (procesamiento multimodal de documentos)
* **Google Drive API & Google Sheets API** (autenticación mediante Cuenta de Servicio)
* **GitHub Actions** (orquestación y ejecución programada en la nube)

## Configuración (Variables de Entorno / GitHub Secrets)
Por seguridad, ninguna credencial se almacena en el código. El flujo requiere configurar los siguientes secretos en `Settings → Secrets and variables → Actions`:
* `GEMINI_API_KEY`: Clave de API de Google AI Studio.
* `DRIVE_FOLDER_ID`: ID de la carpeta de Google Drive donde se suben las facturas.
* `SHEET_ID`: ID de la hoja de cálculo de destino en Google Sheets.
* `GOOGLE_CREDENTIALS_JSON`: Credenciales JSON de la Cuenta de Servicio de Google Cloud.
