import io
import json
import os
import time
from datetime import datetime, timezone, timedelta
import gspread
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

# 1. Cargar variables desde GitHub Secrets
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
DRIVE_FOLDER_ID = os.environ["DRIVE_FOLDER_ID"]
SHEET_ID = os.environ["SHEET_ID"]
CREDS_INFO = json.loads(os.environ["GOOGLE_CREDENTIALS_JSON"])

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]

# 2. Autenticar con Google Drive, Sheets y Gemini
creds = service_account.Credentials.from_service_account_info(CREDS_INFO, scopes=SCOPES)
drive_service = build("drive", "v3", credentials=creds)
gc = gspread.authorize(creds)
workbook = gc.open_by_key(SHEET_ID)
sheet = workbook.sheet1
client = genai.Client(api_key=GEMINI_API_KEY)

PROMPT = """
Analiza esta imagen o documento PDF (enfoque contable/fiscal Venezuela y LATAM).
Puede contener UNA o VARIAS facturas/recibos en la misma imagen o en distintas páginas.

Extrae TODAS las facturas que aparezcan y devuelve SIEMPRE una LISTA (array) JSON estricta, donde cada elemento tenga estas claves exactas:
[
  {
    "fecha": "YYYY-MM-DD (fecha de emisión)",
    "proveedor": "Nombre o razón social del emisor/proveedor (NO el cliente)",
    "rif": "RIF, NIT o ID fiscal del emisor/proveedor (NO el del cliente)",
    "numero_factura": "Número de factura o recibo (o 'N/A')",
    "numero_control": "Número de control fiscal si aparece (o 'N/A')",
    "monto_exento": "Monto exento numérico sin símbolos ni comas de miles, usa punto decimal (o '0.00')",
    "base_imponible": "Base imponible gravada numérica sin símbolos ni comas de miles, usa punto decimal (o '0.00')",
    "iva": "Monto del impuesto/IVA numérico sin símbolos ni comas de miles, usa punto decimal (o '0.00')",
    "total": "Monto total numérico sin símbolos ni comas de miles, usa punto decimal",
    "moneda": "Moneda principal de la factura: USD, VES, EUR, etc."
  }
]

Reglas estrictas:
- MUY IMPORTANTE: Si la imagen o PDF NO es una factura, recibo ni comprobante de compra/gasto (por ejemplo: un memorándum, circular, carta, foto personal o documento sin montos fiscales), devuelve EXCLUSIVAMENTE una lista vacía: []. No inventes datos ni rellenes con N/A.
- Si solo hay una factura, devuelve igualmente una lista con 1 solo objeto: [{...}].
- Si una factura tiene montos en USD y una nota referencial en Bolívares (VES/Bs.), extrae los montos de la moneda principal de facturación.
- Nunca incluyas símbolos de moneda ni separadores de miles en los números (ejemplo correcto: 2100.00).
- Si algún campo de texto no aparece en una factura real, coloca "N/A". Si un monto no aparece, coloca "0.00".
"""


def a_numero(valor):
    try:
        limpio = str(valor).replace(",", "").strip()
        return float(limpio) if limpio and limpio.upper() != "N/A" else 0.0
    except ValueError:
        return 0.0


def es_factura_valida(data):
    total = a_numero(data.get("total", "0"))
    rif = str(data.get("rif", "N/A")).strip().upper()
    num_factura = str(data.get("numero_factura", "N/A")).strip().upper()
    if total <= 0 and rif in ("", "N/A", "NONE") and num_factura in ("", "N/A", "NONE"):
        return False
    return True


def validar_cuadre_contable(data):
    exento = a_numero(data.get("monto_exento", "0"))
    base = a_numero(data.get("base_imponible", "0"))
    iva = a_numero(data.get("iva", "0"))
    total = a_numero(data.get("total", "0"))

    suma = round(exento + base + iva, 2)
    diferencia = round(total - suma, 2)

    if abs(diferencia) > 0.02:
        return (
            f"Descuadre en {data.get('proveedor', 'N/A')} "
            f"(Fact. {data.get('numero_factura', 'N/A')}): "
            f"Exento ({exento:.2f}) + Base ({base:.2f}) + IVA ({iva:.2f}) = {suma:.2f}, "
            f"pero Total indica {total:.2f} (Dif: {diferencia:+.2f})."
        )
    return None


def obtener_hoja_avisos():
    try:
        return workbook.worksheet("Avisos_Sistema")
    except gspread.WorksheetNotFound:
        hoja_avisos = workbook.add_worksheet(title="Avisos_Sistema", rows=200, cols=4)
        hoja_avisos.append_row(
            ["Fecha y Hora", "Archivo", "Estado", "Detalle del Aviso"],
            value_input_option="USER_ENTERED",
        )
        return hoja_avisos


def obtener_archivos_ignorados():
    try:
        hoja_avisos = obtener_hoja_avisos()
        filas = hoja_avisos.get_all_values()[1:]
        return {
            fila[1].strip()
            for fila in filas
            if len(fila) >= 3 and fila[2].strip().upper() == "IGNORADO"
        }
    except Exception:
        return set()


def registrar_aviso(nombre_archivo, estado, detalle):
    try:
        tz_vet = timezone(timedelta(hours=-4))
        ahora = datetime.now(tz_vet).strftime("%Y-%m-%d %H:%M:%S")
        hoja_avisos = obtener_hoja_avisos()
        hoja_avisos.append_row(
            [ahora, nombre_archivo, estado, str(detalle)[:300]],
            value_input_option="USER_ENTERED",
        )
    except Exception as e:
        print(f"  [WARN] No se pudo escribir el aviso en Sheets: {e}")


def main():
    # Leer File_IDs ya procesados (Columna L / 12) y archivos ya ignorados
    processed_ids = set(sheet.col_values(12)[1:])
    ignored_files = obtener_archivos_ignorados()

    query = (
        f"'{DRIVE_FOLDER_ID}' in parents and trashed = false and "
        "(mimeType='image/jpeg' or mimeType='image/png' or mimeType='application/pdf')"
    )
    results = drive_service.files().list(
        q=query, fields="files(id, name, mimeType, webViewLink)"
    ).execute()
    files = results.get("files", [])

    nuevas_facturas = 0
    alertas_cuadre = 0
    ignorados = 0
    errores = 0

    for f in files:
        file_id = f["id"]
        nombre_archivo = f["name"]

        if file_id in processed_ids or nombre_archivo in ignored_files:
            continue

        print(f"Procesando archivo: {nombre_archivo}...")
        try:
            request = drive_service.files().get_media(fileId=file_id)
            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()

            # Reintento automático (hasta 2 intentos) ante fallos temporales de la API
            response = None
            ultimo_error = None
            for intento in range(1, 3):
                try:
                    response = client.models.generate_content(
                        model="gemini-3.5-flash-lite",
                        contents=[
                            types.Part.from_bytes(data=fh.getvalue(), mime_type=f["mimeType"]),
                            PROMPT,
                        ],
                        config=types.GenerateContentConfig(response_mime_type="application/json"),
                    )
                    break
                except Exception as err_api:
                    ultimo_error = err_api
                    print(f"  [AVISO] Intento {intento} fallido en {nombre_archivo}: {err_api}")
                    if intento < 2:
                        time.sleep(6)

            if response is None:
                raise RuntimeError(f"Error de conexión o cuota con IA tras reintentos: {ultimo_error}")

            facturas = json.loads(response.text)
            if isinstance(facturas, dict):
                facturas = [facturas]

            facturas_validas = [d for d in facturas if isinstance(d, dict) and es_factura_valida(d)]

            if not facturas_validas:
                ignorados += 1
                msg = "El archivo no corresponde a una factura o recibo válido (sin montos ni datos fiscales)."
                print(f"  [IGNORADO] {nombre_archivo}: {msg}")
                registrar_aviso(nombre_archivo, "IGNORADO", msg)
                continue

            for data in facturas_validas:
                fila = [
                    data.get("fecha", "N/A"),
                    data.get("proveedor", "N/A"),
                    data.get("rif", "N/A"),
                    data.get("numero_factura", "N/A"),
                    data.get("numero_control", "N/A"),
                    data.get("monto_exento", "0.00"),
                    data.get("base_imponible", "0.00"),
                    data.get("iva", "0.00"),
                    data.get("total", "0.00"),
                    data.get("moneda", "N/A"),
                    f'=HYPERLINK("{f.get("webViewLink", "")}", "{nombre_archivo.replace(chr(34), "")}")',
                    file_id,
                ]
                sheet.append_row(fila, value_input_option="USER_ENTERED")
                nuevas_facturas += 1
                print(f"  -> Guardada: {data.get('proveedor')} | Factura: {data.get('numero_factura')} | Total: {data.get('total')} {data.get('moneda')}")

                alerta = validar_cuadre_contable(data)
                if alerta:
                    alertas_cuadre += 1
                    print(f"  [REVISAR] {alerta}")
                    registrar_aviso(nombre_archivo, "REVISAR", alerta)

            time.sleep(5)

        except json.JSONDecodeError:
            errores += 1
            msg = "El archivo está borroso o no tiene estructura legible de factura."
            print(f"  [ERROR] {nombre_archivo}: {msg}")
            registrar_aviso(nombre_archivo, "ERROR", msg)
            continue
        except Exception as e:
            errores += 1
            print(f"  [ERROR] {nombre_archivo}: {e}")
            registrar_aviso(nombre_archivo, "ERROR", str(e))
            continue

    print(
        f"Proceso finalizado. Facturas nuevas: {nuevas_facturas} | "
        f"Alertas contables: {alertas_cuadre} | Ignorados: {ignorados} | Errores: {errores}"
    )


if __name__ == "__main__":
    main()
