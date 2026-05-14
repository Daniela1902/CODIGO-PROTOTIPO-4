import pygame
import math
import random
import pygame.gfxdraw
import csv
import datetime
import os

# ==============================================================================
# --- PARÁMETROS FÍSICOS Y GEOMÉTRICOS ---
# ==============================================================================
ANCHO_VENTANA, ALTO_VENTANA = 900, 800
CENTRO = (450, 450)
RADIO_INTERNO, ANCHO_CARRIL = 70, 22
RADIO_EXTERNO = RADIO_INTERNO + (ANCHO_CARRIL * 3)
ANCHO_CALZADA, SEPARADOR = ANCHO_CARRIL * 2, 12
ANGULOS_VIAS = [270, 180, 90, 0, 225]
NOMBRES_VIAS = ["Cra 27 (N)", "Av. Q. Seca (E)", "Cra 27 (S)", "Av. Q. Seca (O)", "Boulevard"]

# ==============================================================================
# --- DATOS DE FLUJO POR FRANJA HORARIA (veh/min por entrada) ---
# Orden: [Cra27 N→S, Cra27 S→N, Q.Seca E→O, Q.Seca O→E, Boulevard N→S]
#         idx 0        idx 2       idx 1        idx 3       idx 4
# ==============================================================================
DATOS_ESCENARIOS = {
    "1": {"nombre": "Mañana (7:00–7:30 AM)",    "flujos": [20, 15, 19, 15, 11]},
    "2": {"nombre": "Mediodía (12:00–12:30 PM)", "flujos": [16, 12, 14, 12,  9]},
    "3": {"nombre": "Tarde (6:00–6:30 PM)",      "flujos": [24, 18, 22, 17, 11]},
}
# Mapeo: índice de vía → columna en la tabla
# idx 0 = Cra 27 Norte→Sur, idx 1 = Av. Q. Seca Este→Oeste
# idx 2 = Cra 27 Sur→Norte, idx 3 = Av. Q. Seca Oeste→Este, idx 4 = Boulevard

# ==============================================================================
# --- CONFIGURACIÓN DE SEMÁFOROS — CICLO FIJO 160s ADAPTATIVO ---
# ==============================================================================

# Grupos de fases (vías que comparten verde simultáneamente)
FASES = [
    [0, 2],  # Fase 1: Cra 27 (N→S y S→N)
    [1, 3],  # Fase 2: Av. Quebrada Seca (E→O y O→E)
    [4],     # Fase 3: Boulevard (N→S)
]

# --- CICLO TOTAL: 160 segundos ---
# Estructura: VERDE_F1 + AMBAR + ROJO_SEG + VERDE_F2 + AMBAR + ROJO_SEG + VERDE_F3 + AMBAR + ROJO_SEG
# Transiciones fijas: 3 fases × (3s ámbar + 2s rojo_seg) = 15s de transición
# Verde disponible: 160 - 15 = 145s para repartir entre las 3 fases
DURACION_CICLO    = 160   # segundos — ciclo completo obligatorio
TIEMPO_AMBAR      = 3     # segundos — ámbar fijo (normativa)
TIEMPO_ROJO_SEG   = 2     # segundos — seguridad entre fases

NUM_FASES         = len(FASES)
TIEMPO_TRANSICION = (TIEMPO_AMBAR + TIEMPO_ROJO_SEG) * NUM_FASES  # 15s
TIEMPO_VERDE_TOTAL = DURACION_CICLO - TIEMPO_TRANSICION            # 145s

# Reparto base proporcional al flujo de la tabla (se recalcula al elegir escenario)
# Pesos por defecto: Fase1(Cra27) 40%, Fase2(QSeca) 40%, Fase3(Blvd) 20%
PESOS_FASE_DEFAULT = [0.40, 0.40, 0.20]

# Límites adaptativos dentro del ciclo fijo
TIEMPO_MIN_VERDE_FASE = 20   # Nunca menos de 20s de verde por fase
TIEMPO_MAX_VERDE_FASE = 90   # Nunca más de 90s (deja al menos 55s para las otras 2)

# Umbral de cola para redistribuir tiempo dentro del ciclo
UMBRAL_COLA = 3

# Distancia de detección del sensor virtual (px)
# Vehículos nacen a 600px → 620 cubre toda la calzada
DISTANCIA_DETECCION = 620

# ==============================================================================
# --- ESTADO GLOBAL DEL SEMÁFORO ---
# ==============================================================================
estado_semaforo = {
    "fase_idx"   : 0,        # Fase activa (0,1,2)
    "sub_estado" : "VERDE",  # VERDE | AMBAR | ROJO_SEG
    "t_inicio_fase": 0.0,    # Segundos en que comenzó el sub-estado actual
    "t_inicio_ciclo": 0.0,   # Segundos en que comenzó el ciclo completo
    "verdes_asignados": [0.0, 0.0, 0.0],  # Duración verde asignada a cada fase este ciclo
    "verdes_usados"   : [0.0, 0.0, 0.0],  # Verde real consumido por cada fase
    "ciclos_completados": 0,
    "historico_ciclos": [],   # Para mostrar en el panel
}

def cola_de_via(via_idx, vehiculos):
    """
    Cuenta TODOS los vehículos en la calzada de entrada (cola real):
    detenidos en rojo + avanzando hacia el semáforo.
    Cubre toda la longitud de la calzada hasta el punto de origen (620px).
    """
    return len([
        v for v in vehiculos
        if v.av_idx == via_idx
        and v.estado == "ENTRANDO"
        and v.distancia_recta < DISTANCIA_DETECCION
    ])

def cola_detenida_via(via_idx, vehiculos):
    """
    Cuenta solo los vehículos detenidos o casi detenidos (vel < 0.3 px/frame)
    esperando el semáforo en rojo.
    """
    return len([
        v for v in vehiculos
        if v.av_idx == via_idx
        and v.estado == "ENTRANDO"
        and v.velocidad < 0.3
        and v.distancia_recta < DISTANCIA_DETECCION
    ])

def cola_de_fase(fase_idx, vehiculos):
    """Suma la cola de todas las vías en una fase."""
    return sum(cola_de_via(via, vehiculos) for via in FASES[fase_idx])

def cola_maxima_otras_fases(fase_actual_idx, vehiculos):
    """Retorna la cola máxima de las fases en espera (para priorizar)."""
    return max(
        (cola_de_fase(i, vehiculos) for i in range(len(FASES)) if i != fase_actual_idx),
        default=0
    )

def calcular_verdes_ciclo(flujos_sel, vehiculos):
    """
    Distribuye los 145s de verde entre las 3 fases para el próximo ciclo.
    Base: proporcional al flujo ponderado de la tabla.
    Ajuste: si hay cola real, se da más tiempo a quien más espera.
    Restricción: mín 20s, máx 90s por fase; suma exacta = 145s.
    """
    # Flujo base por fase (suma de flujos de sus vías)
    flujo_fase = [
        sum(flujos_sel[v] for v in FASES[i])
        for i in range(NUM_FASES)
    ]

    # Cola real actual por fase (peso adaptativo)
    cola_fase = [cola_de_fase(i, vehiculos) for i in range(NUM_FASES)]

    # Puntaje combinado: 70% flujo tabla + 30% cola real
    flujo_total = sum(flujo_fase) or 1
    cola_total  = sum(cola_fase)  or 1
    puntajes = [
        0.70 * (flujo_fase[i] / flujo_total) + 0.30 * (cola_fase[i] / cola_total)
        for i in range(NUM_FASES)
    ]
    suma_p = sum(puntajes) or 1

    # Repartir tiempo proporcional al puntaje
    verdes = [TIEMPO_VERDE_TOTAL * (puntajes[i] / suma_p) for i in range(NUM_FASES)]

    # Aplicar límites mín/máx y redistribuir sobrante
    for _ in range(10):  # iteraciones para converger
        ajustado = False
        for i in range(NUM_FASES):
            if verdes[i] < TIEMPO_MIN_VERDE_FASE:
                deficit = TIEMPO_MIN_VERDE_FASE - verdes[i]
                verdes[i] = TIEMPO_MIN_VERDE_FASE
                # Quitar el déficit a las fases con más tiempo
                resto = [j for j in range(NUM_FASES) if j != i and verdes[j] > TIEMPO_MIN_VERDE_FASE]
                for j in resto:
                    q = deficit / len(resto)
                    verdes[j] -= q
                ajustado = True
            elif verdes[i] > TIEMPO_MAX_VERDE_FASE:
                sobrante = verdes[i] - TIEMPO_MAX_VERDE_FASE
                verdes[i] = TIEMPO_MAX_VERDE_FASE
                resto = [j for j in range(NUM_FASES) if j != i]
                for j in resto:
                    verdes[j] += sobrante / len(resto)
                ajustado = True
        if not ajustado:
            break

    # Ajuste fino para que la suma sea exactamente TIEMPO_VERDE_TOTAL
    diff = TIEMPO_VERDE_TOTAL - sum(verdes)
    verdes[0] += diff

    return [round(v, 1) for v in verdes]


def actualizar_semaforo(t_actual_ms, vehiculos, flujos_sel):
    """
    Máquina de estados que garantiza ciclo total = 160s.

    Ciclo:
      [VERDE F0] → [AMBAR] → [ROJO_SEG] →
      [VERDE F1] → [AMBAR] → [ROJO_SEG] →
      [VERDE F2] → [AMBAR] → [ROJO_SEG] → (reinicia ciclo)

    Los verdes son adaptativos (calcular_verdes_ciclo) pero su suma
    siempre es TIEMPO_VERDE_TOTAL (145s), por lo que:
      ciclo total = 145s + 3×(3+2)s = 145+15 = 160s ✓
    """
    global estado_semaforo

    t_actual = t_actual_ms / 1000.0
    duracion = t_actual - estado_semaforo["t_inicio_fase"]
    fase_idx = estado_semaforo["fase_idx"]
    sub      = estado_semaforo["sub_estado"]
    v_asig   = estado_semaforo["verdes_asignados"]

    # Verde asignado a la fase activa
    verde_fase = v_asig[fase_idx] if v_asig[fase_idx] > 0 else TIEMPO_MIN_VERDE_FASE

    if sub == "VERDE":
        estado_semaforo["verdes_usados"][fase_idx] = duracion

        # Fin del verde: se cumplió el tiempo asignado
        if duracion >= verde_fase:
            estado_semaforo["sub_estado"]    = "AMBAR"
            estado_semaforo["t_inicio_fase"] = t_actual

    elif sub == "AMBAR":
        if duracion >= TIEMPO_AMBAR:
            estado_semaforo["sub_estado"]    = "ROJO_SEG"
            estado_semaforo["t_inicio_fase"] = t_actual

    elif sub == "ROJO_SEG":
        if duracion >= TIEMPO_ROJO_SEG:
            siguiente = (fase_idx + 1) % NUM_FASES

            # Si completamos el ciclo (volvemos a fase 0), recalcular verdes
            if siguiente == 0:
                estado_semaforo["ciclos_completados"] += 1
                nuevos = calcular_verdes_ciclo(flujos_sel, vehiculos)
                estado_semaforo["historico_ciclos"].append({
                    "ciclo": estado_semaforo["ciclos_completados"],
                    "verdes": list(v_asig),
                    "usados": list(estado_semaforo["verdes_usados"]),
                })
                if len(estado_semaforo["historico_ciclos"]) > 5:
                    estado_semaforo["historico_ciclos"].pop(0)
                estado_semaforo["verdes_asignados"] = nuevos
                estado_semaforo["verdes_usados"]    = [0.0, 0.0, 0.0]
                estado_semaforo["t_inicio_ciclo"]   = t_actual

            estado_semaforo["fase_idx"]      = siguiente
            estado_semaforo["sub_estado"]    = "VERDE"
            estado_semaforo["t_inicio_fase"] = t_actual


def iniciar_primer_ciclo(flujos_sel, vehiculos, t_inicio_ms):
    """Llama una sola vez al arrancar para asignar los verdes del primer ciclo."""
    global estado_semaforo
    verdes = calcular_verdes_ciclo(flujos_sel, vehiculos)
    estado_semaforo["verdes_asignados"] = verdes
    estado_semaforo["verdes_usados"]    = [0.0, 0.0, 0.0]
    estado_semaforo["t_inicio_fase"]    = t_inicio_ms / 1000.0
    estado_semaforo["t_inicio_ciclo"]   = t_inicio_ms / 1000.0


def obtener_color_via(via_idx):
    """
    Devuelve el color del semáforo para una vía específica
    basándose en el estado global.
    """
    fase_activa = estado_semaforo["fase_idx"]
    sub = estado_semaforo["sub_estado"]

    if via_idx in FASES[fase_activa]:
        if sub == "VERDE":
            return "VERDE"
        elif sub == "AMBAR":
            return "AMARILLO"
        else:  # ROJO_SEG se muestra como rojo
            return "ROJO"
    return "ROJO"

# ==============================================================================
# --- CLASE VEHÍCULO ---
# ==============================================================================
class Vehiculo:
    def __init__(self, av_idx, carril):
        self.av_idx = av_idx
        self.carril = carril
        self.radio_rotonda = RADIO_INTERNO + (ANCHO_CARRIL * carril) + ANCHO_CARRIL / 2
        self.vel_max = random.uniform(2.5, 3.5)
        self.velocidad = self.vel_max
        self.color = random.choice([
            (255, 200, 0), (220, 220, 220), (50, 150, 255), (255, 50, 50)
        ])
        self.t_entrada = pygame.time.get_ticks() / 1000.0
        self.distancia_recta = 600
        self.estado = "ENTRANDO"
        opciones_salida = [i for i in range(len(ANGULOS_VIAS)) if i != av_idx]
        self.salida_idx = random.choice(opciones_salida)
        self.angulo_actual = math.radians(ANGULOS_VIAS[av_idx])
        self.x, self.y, self.heading = 0, 0, 0

    def actualizar(self, vehiculos):
        frenar = False
        distancia_seguridad = 38

        # Actualizar semáforo global UNA VEZ por frame (se llama desde main)
        estado_sem = obtener_color_via(self.av_idx)

        CONFIG_VIAS = {
            0: {"entrada": -1, "salida": 1},
            1: {"entrada": -1, "salida": 1},
            2: {"entrada": -1, "salida": 1},
            3: {"entrada": -1, "salida": 1},
            4: {"entrada": -1, "salida": 1},
        }

        # Frenar en línea de parada si semáforo no es verde
        if self.estado == "ENTRANDO" and estado_sem != "VERDE":
            if 255 < self.distancia_recta < 290:
                frenar = True

        # Distancia de seguridad entre vehículos
        if not frenar:
            for otro in vehiculos:
                if otro == self:
                    continue
                dist = math.hypot(self.x - otro.x, self.y - otro.y)
                if dist < distancia_seguridad:
                    if self.estado == "ENTRANDO" and self.distancia_recta > otro.distancia_recta:
                        frenar = True
                        break

        self.velocidad = (
            max(0, self.velocidad - 0.5) if frenar
            else min(self.vel_max, self.velocidad + 0.1)
        )

        if self.estado == "ENTRANDO":
            self.distancia_recta -= self.velocidad
            rad = math.radians(ANGULOS_VIAS[self.av_idx])
            lado = CONFIG_VIAS[self.av_idx]["entrada"]
            off_val = (SEPARADOR / 2 + ANCHO_CARRIL / 2 + self.carril * ANCHO_CARRIL) * lado
            self.x = CENTRO[0] + self.distancia_recta * math.cos(rad) - math.sin(rad) * off_val
            self.y = CENTRO[1] + self.distancia_recta * math.sin(rad) + math.cos(rad) * off_val
            self.heading = math.degrees(rad) + 180
            if self.distancia_recta <= self.radio_rotonda:
                self.estado = "ROTANDO"
                self.angulo_actual = rad

        elif self.estado == "ROTANDO":
            self.angulo_actual -= (self.velocidad / self.radio_rotonda)
            self.x = CENTRO[0] + self.radio_rotonda * math.cos(self.angulo_actual)
            self.y = CENTRO[1] + self.radio_rotonda * math.sin(self.angulo_actual)
            self.heading = math.degrees(self.angulo_actual) - 90
            ang_salida_rad = math.radians(ANGULOS_VIAS[self.salida_idx])
            diff = (self.angulo_actual - ang_salida_rad + math.pi) % (2 * math.pi) - math.pi
            if abs(diff) < 0.1:
                self.estado = "SALIENDO"
                self.distancia_recta = self.radio_rotonda

        elif self.estado == "SALIENDO":
            self.distancia_recta += self.velocidad
            rad = math.radians(ANGULOS_VIAS[self.salida_idx])
            lado = CONFIG_VIAS[self.salida_idx]["salida"]
            off_val = (SEPARADOR / 2 + ANCHO_CARRIL / 2 + self.carril * ANCHO_CARRIL) * lado
            self.x = CENTRO[0] + self.distancia_recta * math.cos(rad) - math.sin(rad) * off_val
            self.y = CENTRO[1] + self.distancia_recta * math.sin(rad) + math.cos(rad) * off_val
            self.heading = math.degrees(rad)

    def dibujar(self, p):
        surf = pygame.Surface((18, 9), pygame.SRCALPHA)
        pygame.draw.rect(surf, self.color, (0, 0, 18, 9), border_radius=2)
        rot = pygame.transform.rotate(surf, -self.heading)
        p.blit(rot, rot.get_rect(center=(int(self.x), int(self.y))))


# ==============================================================================
# --- FUNCIONES DE DIBUJO ---
# ==============================================================================
def dibujar_arco_punteado(p, r, color):
    for a in range(0, 360, 15):
        pygame.draw.arc(
            p, color,
            (CENTRO[0] - r, CENTRO[1] - r, r * 2, r * 2),
            math.radians(a), math.radians(a + 8), 1
        )

def dibujar_estructura(p, vehiculos):
    p.fill((45, 140, 60))
    for ang in ANGULOS_VIAS:
        rad = math.radians(ang)
        for lado in [-1, 1]:
            off = lado * (ANCHO_CALZADA / 2 + SEPARADOR / 2)
            p1 = (CENTRO[0] + math.cos(rad + 1.57) * (off - ANCHO_CALZADA / 2),
                  CENTRO[1] + math.sin(rad + 1.57) * (off - ANCHO_CALZADA / 2))
            p2 = (CENTRO[0] + math.cos(rad + 1.57) * (off + ANCHO_CALZADA / 2),
                  CENTRO[1] + math.sin(rad + 1.57) * (off + ANCHO_CALZADA / 2))
            p3 = (p2[0] + math.cos(rad) * 800, p2[1] + math.sin(rad) * 800)
            p4 = (p1[0] + math.cos(rad) * 800, p1[1] + math.sin(rad) * 800)
            pygame.draw.polygon(p, (80, 80, 80), [p1, p2, p3, p4])

        for lado in [-1, 1]:
            mid_off = lado * (SEPARADOR / 2 + ANCHO_CARRIL)
            for d in range(120, 700, 40):
                lx = CENTRO[0] + math.cos(rad) * d + math.cos(rad + 1.57) * mid_off
                ly = CENTRO[1] + math.sin(rad) * d + math.sin(rad + 1.57) * mid_off
                pygame.draw.line(p, (255, 255, 255),
                                 (lx, ly),
                                 (lx + math.cos(rad) * 15, ly + math.sin(rad) * 15), 1)

    pygame.gfxdraw.filled_circle(p, CENTRO[0], CENTRO[1], RADIO_EXTERNO, (80, 80, 80))
    dibujar_arco_punteado(p, RADIO_INTERNO + ANCHO_CARRIL, (200, 200, 200))
    dibujar_arco_punteado(p, RADIO_INTERNO + ANCHO_CARRIL * 2, (200, 200, 200))
    pygame.gfxdraw.filled_circle(p, CENTRO[0], CENTRO[1], RADIO_INTERNO, (45, 140, 60))

    # --- SEMÁFOROS ---
    colores_on  = [(255, 0, 0), (255, 230, 0), (0, 255, 0)]
    colores_off = [(40, 0, 0),  (40, 40, 0),   (0, 40, 0)]
    esp = 14

    for i, ang in enumerate(ANGULOS_VIAS):
        rad = math.radians(ang)
        estado = obtener_color_via(i)
        es_vertical = abs(math.sin(rad)) > abs(math.cos(rad))

        distancia_parada = 240
        off_lateral = (SEPARADOR / 2 + ANCHO_CARRIL * 2 + 25) * -1
        sx = CENTRO[0] + distancia_parada * math.cos(rad) - math.sin(rad) * off_lateral
        sy = CENTRO[1] + distancia_parada * math.sin(rad) + math.cos(rad) * off_lateral

        if i == 4:
            largo, ancho_s = 50, 20
            pts = [(-largo / 2, -ancho_s / 2), (largo / 2, -ancho_s / 2),
                   (largo / 2, ancho_s / 2),   (-largo / 2, ancho_s / 2)]
            vertices = [(sx + px * math.cos(rad) - py * math.sin(rad),
                         sy + px * math.sin(rad) + py * math.cos(rad)) for px, py in pts]
            pygame.draw.polygon(p, (15, 15, 15), vertices)
        else:
            an_c, al_c = (20, 50) if es_vertical else (50, 20)
            rect_c = pygame.Rect(0, 0, an_c, al_c)
            rect_c.center = (int(sx), int(sy))
            pygame.draw.rect(p, (15, 15, 15), rect_c, border_radius=5)

        for idx in range(3):
            dist = (idx - 1) * esp
            if i == 4:
                lx = sx + (dist * math.cos(rad))
                ly = sy + (dist * math.sin(rad))
            elif i == 1:
                lx = rect_c.centerx - dist
                ly = rect_c.centery
            elif i == 0:
                lx = rect_c.centerx
                ly = rect_c.centery - dist
            else:
                if es_vertical:
                    lx, ly = rect_c.centerx, rect_c.centery + dist
                else:
                    lx, ly = rect_c.centerx + dist, rect_c.centery

            activo = ((idx == 0 and estado == "ROJO") or
                      (idx == 1 and estado == "AMARILLO") or
                      (idx == 2 and estado == "VERDE"))
            color_foco = colores_on[idx] if activo else colores_off[idx]
            pygame.draw.circle(p, color_foco, (int(lx), int(ly)), 6)
            if activo:
                pygame.draw.circle(p, (255, 255, 255), (int(lx), int(ly)), 2)

    fuente_vias = pygame.font.SysFont("Arial", 10, bold=True)
    for i, nombre in enumerate(NOMBRES_VIAS):
        a = math.radians(ANGULOS_VIAS[i])
        tx, ty = CENTRO[0] + 330 * math.cos(a), CENTRO[1] + 330 * math.sin(a)
        txt = fuente_vias.render(nombre, True, (255, 255, 255))
        rect = txt.get_rect(center=(int(tx), int(ty)))
        bg = pygame.Surface((rect.width + 8, rect.height + 2), pygame.SRCALPHA)
        pygame.draw.rect(bg, (0, 0, 0, 140), bg.get_rect(), border_radius=3)
        p.blit(bg, (rect.x - 4, rect.y - 1))
        p.blit(txt, rect)


def dibujar_panel_unificado(p, flujo, rec, esp, cant, nombre_escenario, vehiculos, flujos_seleccionados):
    """Panel único — esquina superior derecha. 290 × 320 px."""
    global estado_semaforo
    t_actual_seg = pygame.time.get_ticks() / 1000.0
    duracion     = t_actual_seg - estado_semaforo["t_inicio_fase"]
    fase_idx     = estado_semaforo["fase_idx"]
    sub          = estado_semaforo["sub_estado"]
    v_asig       = estado_semaforo["verdes_asignados"]
    ciclos_n     = estado_semaforo["ciclos_completados"]
    t_ciclo      = t_actual_seg - estado_semaforo["t_inicio_ciclo"]
    prog_ciclo   = min(t_ciclo / DURACION_CICLO, 1.0)
    t_rest       = max(0, DURACION_CICLO - t_ciclo)

    PW, PH   = 290, 320
    MX, MY   = 606, 16
    PAD      = 11
    BAR_W    = PW - PAD * 2
    FILA_H   = 19

    CYAN         = (0, 190, 255)
    GRIS         = (110, 128, 148)
    SEP          = (28, 50, 70)
    COLORES_FASE = [(0, 205, 85), (55, 148, 255), (255, 172, 0)]
    COLORES_SEM  = {"VERDE": (0, 218, 78), "AMARILLO": (255, 222, 0), "ROJO": (255, 58, 58)}

    # ── Fondo ────────────────────────────────────────────────────────────────
    surf = pygame.Surface((PW, PH), pygame.SRCALPHA)
    pygame.draw.rect(surf, (7, 15, 26, 238), (0, 0, PW, PH), border_radius=10)
    p.blit(surf, (MX, MY))
    pygame.draw.rect(p, (0, 168, 228), (MX, MY, PW, PH), 2, border_radius=10)

    # ── Fuentes ──────────────────────────────────────────────────────────────
    f_tit = pygame.font.SysFont("Verdana",  10, bold=True)
    f_sub = pygame.font.SysFont("Verdana",   8)
    f_val = pygame.font.SysFont("Consolas", 16, bold=True)
    f_uni = pygame.font.SysFont("Verdana",   8, bold=True)
    f_hdr = pygame.font.SysFont("Verdana",   8, bold=True)
    f_dat = pygame.font.SysFont("Consolas", 10, bold=True)
    f_sm  = pygame.font.SysFont("Consolas",  9)

    y = MY + PAD

    # ── Encabezado ────────────────────────────────────────────────────────────
    p.blit(f_tit.render("MONITOR VIAL UDI", True, CYAN), (MX + PAD, y))
    y += 14
    p.blit(f_sub.render(nombre_escenario[:36], True, (148, 222, 158)), (MX + PAD, y))
    y += 12
    pygame.draw.line(p, SEP, (MX + 5, y), (MX + PW - 5, y)); y += 6

    # ── Métricas 2 × 2 ───────────────────────────────────────────────────────
    metrics = [
        ("VEHÍCULOS", f"{cant}",      "veh"),
        ("ESPERA",    f"{esp:.1f}",   "seg"),
        ("FLUJO",     f"{flujo:.1f}", "v/m"),
        ("RECORRIDO", f"{rec:.1f}",   "seg"),
    ]
    COL = PW // 2
    for idx, (lbl, val, uni) in enumerate(metrics):
        cx = MX + PAD + (idx % 2) * COL
        cy = y + (idx // 2) * 34
        p.blit(f_hdr.render(lbl, True, GRIS), (cx, cy))
        tv = f_val.render(val, True, (255, 255, 255))
        p.blit(tv, (cx, cy + 12))
        p.blit(f_uni.render(uni, True, CYAN), (cx + tv.get_width() + 3, cy + 16))
    y += 72

    # Barra de saturación
    pct   = min(cant / 50, 1.0)
    c_sat = (0, 222, 122) if pct < 0.4 else (255, 222, 55) if pct < 0.8 else (255, 58, 58)
    pygame.draw.rect(p, (20, 34, 48), (MX + PAD, y, BAR_W, 7), border_radius=3)
    pygame.draw.rect(p, c_sat,        (MX + PAD, y, int(BAR_W * pct), 7), border_radius=3)
    y += 11
    pygame.draw.line(p, SEP, (MX + 5, y), (MX + PW - 5, y)); y += 6

    # ── Ciclo ─────────────────────────────────────────────────────────────────
    lbl_c = f_tit.render("CICLO 160s", True, (0, 162, 212))
    val_c = f_dat.render(f"#{ciclos_n}  ←{t_rest:.0f}s", True, (195, 200, 210))
    p.blit(lbl_c, (MX + PAD, y))
    p.blit(val_c, (MX + PW - PAD - val_c.get_width(), y + 1))
    y += 15

    pygame.draw.rect(p, (18, 23, 34), (MX + PAD, y, BAR_W, 9), border_radius=4)
    x_cur = MX + PAD
    for i in range(NUM_FASES):
        sw = int(BAR_W * (v_asig[i] / DURACION_CICLO)) if sum(v_asig) > 0 else BAR_W // 3
        if sw > 1:
            pygame.draw.rect(p, COLORES_FASE[i], (x_cur, y, sw - 1, 9), border_radius=3)
        x_cur += sw
    cx_cur = MX + PAD + int(BAR_W * prog_ciclo)
    pygame.draw.rect(p, (255, 255, 255), (cx_cur - 1, y - 1, 2, 11))
    y += 14
    pygame.draw.line(p, SEP, (MX + 5, y), (MX + PW - 5, y)); y += 4

    # ── Tabla de vías ─────────────────────────────────────────────────────────
    C_NOM = MX + PAD
    C_TOT = MX + 172
    C_DET = MX + 200
    C_VRD = MX + 228
    C_PRG = MX + 258

    p.blit(f_hdr.render("VÍA", True, (65, 90, 115)), (C_NOM, y))
    p.blit(f_hdr.render("TOT", True, (65, 90, 115)), (C_TOT, y))
    p.blit(f_hdr.render("DET", True, (208, 112, 42)), (C_DET, y))
    p.blit(f_hdr.render("VRD", True, (0,  158,  68)), (C_VRD, y))
    y += 12
    pygame.draw.line(p, SEP, (MX + 5, y), (MX + PW - 5, y)); y += 3

    for i, nombre in enumerate(NOMBRES_VIAS):
        total = cola_de_via(i, vehiculos)
        det   = cola_detenida_via(i, vehiculos)
        csem  = obtener_color_via(i)
        actv  = i in FASES[fase_idx]
        fv    = next(f for f in range(NUM_FASES) if i in FASES[f])
        verd  = v_asig[fv] if v_asig[fv] > 0 else 0
        YF    = y + i * FILA_H

        if actv:
            pygame.draw.rect(p, (10, 42, 24), (MX + 4, YF - 1, PW - 8, FILA_H - 2), border_radius=2)

        pygame.draw.circle(p, COLORES_SEM[csem], (MX + PAD + 5, YF + 8), 5)
        nc = nombre.replace("Av. Q. Seca", "QSeca").replace("Cra 27", "Cra27")
        p.blit(f_dat.render(nc, True, (0, 242, 115) if actv else (162, 172, 185)), (MX + PAD + 15, YF + 2))

        ct = (0, 200, 78) if total < 4 else (255, 200, 0) if total < 8 else (255, 58, 58)
        p.blit(f_dat.render(f"{total:2d}", True, ct), (C_TOT, YF + 2))

        cd = (248, 118, 52) if det > 0 else (45, 50, 58)
        p.blit(f_dat.render(f"{det:2d}", True, cd), (C_DET, YF + 2))

        p.blit(f_dat.render(f"{verd:.0f}s", True, COLORES_FASE[fv]), (C_VRD, YF + 2))

        if actv and sub == "VERDE" and verd > 0:
            bw = int(22 * min(duracion / verd, 1.0))
            pygame.draw.rect(p, (26, 30, 38), (C_PRG, YF + 5, 22, 8), border_radius=2)
            pygame.draw.rect(p, COLORES_FASE[fv], (C_PRG, YF + 5, bw, 8), border_radius=2)

    y += 5 * FILA_H + 3
    pygame.draw.line(p, SEP, (MX + 5, y), (MX + PW - 5, y)); y += 4

    # ── Decisión IA ───────────────────────────────────────────────────────────
    cola_act = cola_de_fase(fase_idx, vehiculos)
    vfa      = v_asig[fase_idx] if v_asig[fase_idx] > 0 else 20

    if sub == "AMBAR":
        msg, cm = "Ámbar → cambiando fase",      (255, 215, 0)
    elif sub == "ROJO_SEG":
        msg, cm = "Rojo seg. → limpiando",        (255, 70, 70)
    elif cola_act > 0:
        msg, cm = f"Cola:{cola_act}v  {duracion:.0f}s/{vfa:.0f}s", (0, 232, 112)
    else:
        msg, cm = f"Libre  {duracion:.0f}s/{vfa:.0f}s",            (122, 178, 255)

    p.blit(f_hdr.render("IA:", True, CYAN),    (MX + PAD, y))
    p.blit(f_sm.render(msg, True, cm),          (MX + PAD + 26, y))
    y += 13

    if sub == "VERDE" and vfa > 0:
        p2 = min(duracion / vfa, 1.0)
        cb = (0, 202, 78) if p2 < 0.6 else (255, 202, 0) if p2 < 0.88 else (255, 58, 58)
    elif sub == "AMBAR":
        p2 = min(duracion / TIEMPO_AMBAR, 1.0); cb = (255, 215, 0)
    else:
        p2 = 1.0; cb = (255, 58, 58)
    pygame.draw.rect(p, (22, 28, 40), (MX + PAD, y, BAR_W, 6), border_radius=2)
    pygame.draw.rect(p, cb,            (MX + PAD, y, int(BAR_W * p2), 6), border_radius=2)
    y += 10

    # ── Leyenda + [S] ─────────────────────────────────────────────────────────
    lx = MX + PAD
    for i, lbl in enumerate(["F1:Cra27", "F2:QSeca", "F3:Blvd"]):
        pygame.draw.rect(p, COLORES_FASE[i], (lx, y, 7, 7), border_radius=1)
        p.blit(f_sm.render(lbl, True, (80, 88, 100)), (lx + 9, y - 1))
        lx += 82
    ts = f_uni.render("[S] Guardar", True, (255, 200, 0))
    p.blit(ts, (MX + PW - PAD - ts.get_width(), y - 1))


def guardar_metricas_csv(escenario_nombre, vehiculos_cont, espera, recorrido, tiempo_sim):
    directorio_actual = os.path.dirname(os.path.abspath(__file__))
    ruta_completa = os.path.join(directorio_actual, "reporte_simulacion_semaforos.csv")
    columnas = ["Fecha", "Escenario", "Vehiculos", "Espera Promedio", "Recorrido Promedio", "Tiempo Sim"]
    existe = os.path.isfile(ruta_completa)
    try:
        with open(ruta_completa, mode='a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            if not existe:
                writer.writerow(columnas)
            writer.writerow([
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                escenario_nombre, vehiculos_cont,
                f"{espera:.2f}", f"{recorrido:.2f}", f"{tiempo_sim:.2f}"
            ])
        print(f"\n[ARCHIVO GUARDADO EN]: {ruta_completa}")
    except Exception as e:
        print(f"\n[ERROR AL GUARDAR]: {e}")


# ==============================================================================
# --- FUNCIÓN PRINCIPAL ---
# ==============================================================================
def main():
    pygame.init()

    print("\n─── SIMULACIÓN DE SEMÁFOROS ADAPTATIVOS ───")
    print("Datos de campo: Intercambiador Cra 27 / Av. Quebrada Seca / Boulevard")
    print()
    for k, v in DATOS_ESCENARIOS.items():
        print(f"  {k}. {v['nombre']}")
    opcion = input("\nSeleccione la franja horaria (1, 2 o 3): ").strip()
    if opcion not in DATOS_ESCENARIOS:
        opcion = "1"

    escenario      = DATOS_ESCENARIOS[opcion]
    nombre_actual  = escenario["nombre"]
    flujos_sel     = escenario["flujos"]  # [N, E, S, O, Blvd]

    # Inicializar estado del semáforo
    estado_semaforo["t_inicio_fase"] = 0.0
    estado_semaforo["fase_idx"]      = 0
    estado_semaforo["sub_estado"]    = "VERDE"

    pantalla = pygame.display.set_mode((ANCHO_VENTANA, ALTO_VENTANA))
    pygame.display.set_caption(f"Semáforos Adaptativos — {nombre_actual} | Ciclo: 160s")
    reloj = pygame.time.Clock()

    vehiculos   = []
    v_pasados   = 0
    t_inicio    = pygame.time.get_ticks()
    suma_recorrido = 0
    suma_espera    = 0

    # Inicializar t_inicio_fase en tiempo real
    estado_semaforo["t_inicio_fase"] = t_inicio / 1000.0

    # Calcular y asignar verdes del primer ciclo
    iniciar_primer_ciclo(flujos_sel, vehiculos, pygame.time.get_ticks())

    ejecutando = True
    while ejecutando:
        reloj.tick(60)
        t_ms       = pygame.time.get_ticks()
        t_total_min = (t_ms - t_inicio) / 60000.0

        # --- ACTUALIZAR SEMÁFORO ADAPTATIVO (1 vez por frame) ---
        actualizar_semaforo(t_ms, vehiculos, flujos_sel)

        # --- GENERACIÓN DE VEHÍCULOS según flujo de la tabla ---
        for i, flujo_min in enumerate(flujos_sel):
            # flujo_min = vehículos/minuto → probabilidad por frame (60 fps)
            prob_por_frame = flujo_min / 60.0 / 60.0
            if random.random() < prob_por_frame:
                vehiculos.append(Vehiculo(i, random.randint(0, 1)))

        # --- MÉTRICAS ---
        prom_rec = suma_recorrido / v_pasados if v_pasados > 0 else 0
        prom_esp = suma_espera / (len(vehiculos) + v_pasados) if (len(vehiculos) + v_pasados) > 0 else 0
        f_flujo  = v_pasados / t_total_min if t_total_min > 0 else 0

        # --- EVENTOS ---
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                guardar_metricas_csv(nombre_actual, len(vehiculos), prom_esp, prom_rec, t_total_min)
                ejecutando = False
            if e.type == pygame.KEYDOWN and e.key == pygame.K_s:
                guardar_metricas_csv(nombre_actual + "_Manual", len(vehiculos), prom_esp, prom_rec, t_total_min)

        # --- SIMULACIÓN ---
        dibujar_estructura(pantalla, vehiculos)

        for v in vehiculos[:]:
            v.actualizar(vehiculos)
            v.dibujar(pantalla)

            if v.velocidad < 0.5:
                suma_espera += (1 / 60)

            if v.estado == "SALIENDO" and v.distancia_recta > 750:
                v_pasados += 1
                suma_recorrido += (t_ms / 1000.0) - v.t_entrada
                vehiculos.remove(v)

        dibujar_panel_unificado(pantalla, f_flujo, prom_rec, prom_esp, len(vehiculos), nombre_actual, vehiculos, flujos_sel)

        pygame.display.flip()

    pygame.quit()


if __name__ == "__main__":
    main()