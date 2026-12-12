import io
import json
import os
import re
import time
from datetime import datetime, timezone, timedelta
import gspread
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

# 1. Cargar variables desde GitHub Secrets o entorno local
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


def clave_factura(rif, num_factura):
    r = re.sub(r"[^A-Z0-9]", "", str(rif or "").upper())
    n = re.sub(r"[^A-Z0-9]", "", str(num_factura or "").upper())
    invalidos = ("", "NA", "NONE", "NULL")
    if r in invalidos or n in invalidos:
        return None
    return f"{r}|{n}"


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


def obtener_hoja_control():
    try:
        return workbook.worksheet("Control_Archivos")
    except gspread.WorksheetNotFound:
        hoja_control = workbook.add_worksheet(title="Control_Archivos", rows=500, cols=3)
        hoja_control.append_row(
            ["File_ID", "Archivo", "Facturas_Esperadas"],
            value_input_option="USER_ENTERED",
        )
        try:
            hoja_control.hide()
        except Exception:
            pass
        return hoja_control


def cargar_control_archivos(hoja_control):
    control = {}
    filas = hoja_control.get_all_values()
    for idx, fila in enumerate(filas[1:], start=2):
        if len(fila) >= 3 and fila[0].strip():
            try:
                esperadas = int(fila[2])
            except ValueError:
                esperadas = 0
            control[fila[0].strip()] = {
                "fila": idx,
                "nombre": fila[1].strip(),
                "esperadas": esperadas,
            }
    return control


def guardar_en_control(hoja_control, control, file_id, nombre_archivo, esperadas):
    if file_id in control:
        fila_idx = control[file_id]["fila"]
        hoja_control.update_cell(fila_idx, 3, esperadas)
        control[file_id]["esperadas"] = esperadas
    else:
        hoja_control.append_row(
            [file_id, nombre_archivo, esperadas],
            value_input_option="USER_ENTERED",
        )
        control[file_id] = {
            "fila": len(control) + 2,
            "nombre": nombre_archivo,
            "esperadas": esperadas,
        }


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
    # Si la hoja está en blanco, crear los encabezados automáticamente (Columnas A a L)
    encabezados = [
        "Fecha", "Proveedor", "RIF", "N° Factura", "N° Control",
        "Monto Exento", "Base Imponible", "IVA", "Total", "Moneda",
        "Enlace Drive", "File_ID",
    ]
    if not sheet.row_values(1):
        sheet.append_row(encabezados, value_input_option="USER_ENTERED")

    # Leer estado actual de Hoja 1 (una sola llamada)
    filas_hoja = sheet.get_all_values()[1:]
    conteo_actual = {}
    claves_existentes = set()

    for fila in filas_hoja:
        if len(fila) >= 4:
            clave = clave_factura(fila[2], fila[3])
            if clave:
                claves_existentes.add(clave)
        if len(fila) >= 12 and fila[11].strip():
            fid = fila[11].strip()
            conteo_actual[fid] = conteo_actual.get(fid, 0) + 1

    hoja_control = obtener_hoja_control()
    control = cargar_control_archivos(hoja_control)
    ignored_files = obtener_archivos_ignorados()

    query = (
        f"'{DRIVE_FOLDER_ID}' in parents and trashed = false and "
        "(mimeType='image/jpeg' or mimeType='image/png' or mimeType='application/pdf')"
    )
    results = drive_service.files().list(
        q=query, fields="files(id, name, mimeType, webViewLink)"
    ).execute()
    files = results.get("files", [])
    mapa_nombres = {f["id"]: f["name"] for f in files}

    # Sincronizar archivos que ya existían en Hoja 1 antes de crear Control_Archivos
    for fid, cant in conteo_actual.items():
        if fid not in control:
            guardar_en_control(hoja_control, control, fid, mapa_nombres.get(fid, "Archivo previo"), cant)

    nuevas_facturas = 0
    restauradas = 0
    duplicados = 0
    alertas_cuadre = 0
    ignorados = 0
    errores = 0

    for f in files:
        file_id = f["id"]
        nombre_archivo = f["name"]

        if nombre_archivo in ignored_files:
            continue

        actuales = conteo_actual.get(file_id, 0)
        modo_restauracion = False

        if file_id in control:
            esperadas = control[file_id]["esperadas"]
            if actuales >= esperadas:
                continue  # Archivo completo (0 llamadas a Gemini)
            modo_restauracion = True
            print(
                f"Detectadas filas faltantes en '{nombre_archivo}' "
                f"({actuales}/{esperadas}). Iniciando restauración..."
            )
        else:
            print(f"Procesando archivo nuevo: {nombre_archivo}...")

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

            guardadas_archivo = 0

            for data in facturas_validas:
                clave = clave_factura(data.get("rif", ""), data.get("numero_factura", ""))
                if clave and clave in claves_existentes:
                    if modo_restauracion:
                        # Esta factura seguía intacta en Hoja 1; la omitimos sin duplicar
                        continue
                    duplicados += 1
                    msg_dup = (
                        f"Factura duplicada bloqueada: {data.get('proveedor', 'N/A')} "
                        f"(RIF {data.get('rif', 'N/A')} | Fact. {data.get('numero_factura', 'N/A')}) "
                        f"ya existe en Hoja 1."
                    )
                    print(f"  [DUPLICADO] {msg_dup}")
                    registrar_aviso(nombre_archivo, "DUPLICADO", msg_dup)
                    continue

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
                guardadas_archivo += 1
                if clave:
                    claves_existentes.add(clave)

                if modo_restauracion:
                    restauradas += 1
                    print(f"  -> Restaurada: {data.get('proveedor')} | Factura: {data.get('numero_factura')}")
                else:
                    nuevas_facturas += 1
                    print(f"  -> Guardada: {data.get('proveedor')} | Factura: {data.get('numero_factura')} | Total: {data.get('total')} {data.get('moneda')}")

                alerta = validar_cuadre_contable(data)
                if alerta:
                    alertas_cuadre += 1
                    print(f"  [REVISAR] {alerta}")
                    registrar_aviso(nombre_archivo, "REVISAR", alerta)

            # Actualizar conteo esperado en Control_Archivos
            total_final_archivo = actuales + guardadas_archivo
            guardar_en_control(hoja_control, control, file_id, nombre_archivo, total_final_archivo)

            if modo_restauracion and guardadas_archivo > 0:
                registrar_aviso(
                    nombre_archivo,
                    "RESTAURADO",
                    f"Se detectaron filas eliminadas en Hoja 1 y se restauró automáticamente {guardadas_archivo} factura(s) faltante(s).",
                )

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
        f"Proceso finalizado. Nuevas: {nuevas_facturas} | Restauradas: {restauradas} | "
        f"Duplicados bloqueados: {duplicados} | Alertas contables: {alertas_cuadre} | "
        f"Ignorados: {ignorados} | Errores: {errores}"
    )


if __name__ == "__main__":
    main()
