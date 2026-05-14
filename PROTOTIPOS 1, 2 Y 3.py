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
# ██████████████████████████████████████████████████████████████████████████████
#
#   SELECTOR DE PROTOTIPO
#   ─────────────────────
#   Descomenta UNO solo de los tres bloques de PROTOTIPO_ACTIVO = ...
#   y deja comentados los otros dos.
#
#   PROTOTIPO 1 → Sin semáforos
#                 Todas las vías permanecen en verde permanente.
#                 Sirve para medir el flujo libre máximo sin restricciones.
#
#   PROTOTIPO 2 → Semáforos intercalados (una vía a la vez, ciclo completo 160s)
#                 Cada vía recibe verde exclusivo durante 153s antes de ceder
#                 el paso a la siguiente. Orden: Cra27N→Blvd→QSecaE→Cra27S→QSecaO
#                 Mientras una vía tiene verde, las otras 4 están en rojo.
#
#   PROTOTIPO 3 ✅ ACTIVO → Semáforos por pares (vías alternas simultáneas)
#                 Fase 1: Cra 27 Norte + Cra 27 Sur (ambas verdes al mismo tiempo)
#                 Fase 2: Av. Q. Seca Este + Av. Q. Seca Oeste (ambas verdes)
#                 Fase 3: Boulevard (verde exclusivo)
#                 Tiempos: Verde F1=60s, Verde F2=50s, Verde F3=50s, Ámbar=3s, RojoSeg=2s
#
# ██████████████████████████████████████████████████████████████████████████████
# ==============================================================================

PROTOTIPO_ACTIVO = 1   # ← Descomenta esta línea para activar Prototipo 1
# PROTOTIPO_ACTIVO = 2   # ← Descomenta esta línea para activar Prototipo 2
# PROTOTIPO_ACTIVO = 3     # ← Descomenta esta línea para activar Prototipo 3

DURACION_CICLO = 160

# ==============================================================================
# --- DATOS DE CAMPO (aforo real Mesón de los Búcaros) ---
# Fuente: conteo vehicular en campo, 30 min por franja
# Orden: [Cra27(N→S), Cra27(S→N), QSeca(E→O), QSeca(O→E), Boulevard(N→S)]
# Conteos brutos ÷ 30 min = vehículos/minuto por carril de entrada
#
#   Franja        Cra27N  Cra27S  QSecaE  QSecaO  Blvd   (veh/30min en campo)
#   Mañana        618     572     471     457     355
#   Mediodía      481     449     383     379     296
#   Tarde         721     673     542     518     347
# ==============================================================================
DATOS_ESCENARIOS = {
    "1": {
        "nombre": "Mañana (7:00–7:30 AM)",
        "flujos": [21, 19, 16, 15, 12]   # 618÷30≈21, 572÷30≈19, 471÷30≈16, 457÷30≈15, 355÷30≈12
    },
    "2": {
        "nombre": "Mediodía (12:00–12:30 PM)",
        "flujos": [16, 15, 13, 13, 10]   # 481÷30≈16, 449÷30≈15, 383÷30≈13, 379÷30≈13, 296÷30≈10
    },
    "3": {
        "nombre": "Tarde (6:00–6:30 PM)",
        "flujos": [24, 22, 18, 17, 12]   # 721÷30≈24, 673÷30≈22, 542÷30≈18, 518÷30≈17, 347÷30≈12
    },
}

# Tiempos de verde proporcionales al flujo de campo (franja Tarde como referencia)
# Flujo total tarde = 24+22+18+17+12 = 93 veh/min
# Fase 1 (Cra27):   24+22 = 46 → 46/93 = 49.5% → 145s × 49.5% ≈ 72s  (mín 20, máx 90)
# Fase 2 (QSeca):   18+17 = 35 → 35/93 = 37.6% → 145s × 37.6% ≈ 55s
# Fase 3 (Blvd):       12 → 12/93 = 12.9% → 145s × 12.9% ≈ 18s → sube a mín 20s
# Transiciones: 3 fases × (3s ámbar + 2s rojo_seg) = 15s → ciclo total = 72+55+20+15 = 162s ≈ 160s
TIEMPOS = {
    "VERDE_F1": 72,   # Cra 27 N+S  — corredor de mayor flujo (46 veh/min tarde)
    "AMBAR":     3,   # Constante normativa
    "VERDE_F2": 55,   # Q. Seca E+O — segundo corredor (35 veh/min tarde)
    "VERDE_F3": 20,   # Boulevard   — menor flujo (12 veh/min tarde), mínimo normativo
    "ROJO_SEG":  2    # Margen de seguridad entre fases
}

# Organización de accesos por fases para el intercambiador
FASE_1 = [0, 2]  # Cra 27 (N y S)
FASE_2 = [1, 3]  # Av. Quebrada Seca (E y O)
FASE_3 = [4]     # Boulevard


# ==============================================================================
# PROTOTIPO 1 — SIN SEMÁFOROS
# Todas las vías en verde permanente, no hay lógica de fases ni ciclos.
# Para activar: pon PROTOTIPO_ACTIVO = 1 arriba.
# ==============================================================================
def _semaforo_prototipo1(av_idx, t_actual_ms):
    # Sin semáforos: siempre verde para todos
    return "VERDE"


# ==============================================================================
# PROTOTIPO 2 — SEMÁFOROS INTERCALADOS (una vía a la vez, proporcional al flujo)
# Cada vía recibe verde exclusivo proporcional a su flujo de campo (franja Tarde).
# Ciclo total = suma de duraciones individuales ≈ 171s.
# Orden: Cra27(N) → Cra27(S) → QSeca(E) → QSeca(O) → Boulevard → (repite)
# Mientras una vía tiene verde, las otras 4 están en rojo.
# Para activar: pon PROTOTIPO_ACTIVO = 2 arriba.
# ------------------------------------------------------------------------------
# Duraciones por vía calculadas sobre 145s de verde disponible:
#   Cra27 N  (24 veh/min): 24/93×145 ≈ 37s verde + 5s trans = 42s
#   Cra27 S  (22 veh/min): 22/93×145 ≈ 34s verde + 5s trans = 39s
#   QSeca E  (18 veh/min): 18/93×145 ≈ 28s verde + 5s trans = 33s
#   QSeca O  (17 veh/min): 17/93×145 ≈ 27s verde + 5s trans = 32s
#   Boulevard(12 veh/min): 12/93×145 ≈ 20s verde + 5s trans = 25s
#   Total ciclo = 42+39+33+32+25 = 171s
# ==============================================================================
_P2_ORDEN      = [0, 2, 1, 3, 4]   # Cra27N → Cra27S → QSecaE → QSecaO → Boulevard
_P2_DURACIONES = [42, 39, 33, 32, 25]  # segundos por fase (verde + ámbar + rojo_seg)

def _semaforo_prototipo2(av_idx, t_actual_ms):
    ciclo_total_ms = sum(_P2_DURACIONES) * 1000
    t_ciclo        = (t_actual_ms % ciclo_total_ms) / 1000.0

    acumulado       = 0
    posicion_actual = 0
    t_dentro_fase   = 0
    for pos, dur in enumerate(_P2_DURACIONES):
        if t_ciclo < acumulado + dur:
            posicion_actual = pos
            t_dentro_fase   = t_ciclo - acumulado
            break
        acumulado += dur

    semaforo_activo = _P2_ORDEN[posicion_actual]
    dur_fase        = _P2_DURACIONES[posicion_actual]
    am              = TIEMPOS["AMBAR"]
    rs              = TIEMPOS["ROJO_SEG"]

    if av_idx == semaforo_activo:
        if t_dentro_fase < (dur_fase - am - rs):
            return "VERDE"
        elif t_dentro_fase < (dur_fase - rs):
            return "AMARILLO"
    return "ROJO"


# ==============================================================================
# PROTOTIPO 3 — SEMÁFOROS POR PARES (vías alternas simultáneas, ciclo ~162s)
# Las vías del mismo corredor se encienden al mismo tiempo:
#   Fase 1: Cra 27 Norte + Cra 27 Sur  →  72s verde + 3s ámbar + 2s rojo_seg = 77s
#   Fase 2: Q. Seca Este + Q. Seca Oeste → 55s verde + 3s ámbar + 2s rojo_seg = 60s
#   Fase 3: Boulevard                  →  20s verde + 3s ámbar + 2s rojo_seg = 25s
# Total ciclo: 77 + 60 + 25 = 162s
# Tiempos proporcionales al flujo de campo (franja Tarde, 93 veh/min total).
# Para activar: pon PROTOTIPO_ACTIVO = 3 arriba.
# ==============================================================================
def _semaforo_prototipo3(av_idx, t_actual_ms):
    v1 = TIEMPOS["VERDE_F1"]   # 60s
    v2 = TIEMPOS["VERDE_F2"]   # 50s
    v3 = TIEMPOS["VERDE_F3"]   # 50s
    am = TIEMPOS["AMBAR"]      # 3s
    rs = TIEMPOS["ROJO_SEG"]   # 2s

    # Duración de cada fase incluyendo transición
    dur_f1 = v1 + am + rs   # 65s
    dur_f2 = v2 + am + rs   # 55s
    dur_f3 = v3 + am + rs   # 55s
    ciclo  = dur_f1 + dur_f2 + dur_f3   # 175s total

    t = (t_actual_ms / 1000.0) % ciclo

    # Determinar en qué fase estamos y el tiempo dentro de ella
    if t < dur_f1:
        fase_actual = 1
        t_fase = t
        verde_dur = v1
    elif t < dur_f1 + dur_f2:
        fase_actual = 2
        t_fase = t - dur_f1
        verde_dur = v2
    else:
        fase_actual = 3
        t_fase = t - dur_f1 - dur_f2
        verde_dur = v3

    # Vías activas por fase
    vias_por_fase = {1: FASE_1, 2: FASE_2, 3: FASE_3}
    vias_activas  = vias_por_fase[fase_actual]

    if av_idx in vias_activas:
        if t_fase < verde_dur:
            return "VERDE"
        elif t_fase < verde_dur + am:
            return "AMARILLO"
    return "ROJO"


# ==============================================================================
# FUNCIÓN PÚBLICA — enruta al prototipo activo
# Esta es la única función que llama el resto del código.
# ==============================================================================
def obtener_estado_semaforo(av_idx, t_actual_ms):
    if PROTOTIPO_ACTIVO == 1:
        return _semaforo_prototipo1(av_idx, t_actual_ms)
    elif PROTOTIPO_ACTIVO == 2:
        return _semaforo_prototipo2(av_idx, t_actual_ms)
    else:
        return _semaforo_prototipo3(av_idx, t_actual_ms)

  
# ==============================================================================
# --- FUNCIONES AUXILIARES ---
# ==============================================================================
def elegir_escenario():
    print("\n--- CONFIGURACIÓN DE FLUJO VEHICULAR ---")
    print("1. Mañana (7:00 - 7:30 AM)")
    print("2. Mediodía (12:00 - 12:30 PM)")
    print("3. Tarde (6:00 - 6:30 PM)")
    opcion = input("Seleccione la franja a simular (1, 2 o 3): ")
    datos = {
        "1": [20, 19, 15, 15, 11], 
        "2": [16, 14, 12, 12, 9],  
        "3": [24, 22, 18, 17, 11]  
    }
    return datos.get(opcion, datos["1"])

# ==============================================================================
# --- CLASE VEHÍCULO ---
# ==============================================================================
class Vehiculo:
    def __init__(self, av_idx, carril):
        self.av_idx = av_idx
        self.carril = carril
        self.radio_rotonda = RADIO_INTERNO + (ANCHO_CARRIL * carril) + ANCHO_CARRIL/2
        self.vel_max = random.uniform(2.5, 3.5)
        self.velocidad = self.vel_max
        self.color = random.choice([(255, 200, 0), (220, 220, 220), (50, 150, 255), (255, 50, 50)])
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
        estado_semaforo = obtener_estado_semaforo(self.av_idx, pygame.time.get_ticks())
        
        # --- CONFIGURACIÓN DE FLUJO SEGÚN GOOGLE MAPS ---
        # 1 = Desplazamiento positivo, -1 = Desplazamiento negativo respecto al eje
        # 0:27(N), 1:Q.Seca(E), 2:27(S), 3:Q.Seca(O), 4:Boulevard
        CONFIG_VIAS = {
            0: {"entrada": -1, "salida": 1},  # Cra 27 (N)
            1: {"entrada": -1, "salida": 1},  # Av. Q. Seca (E)
            2: {"entrada": -1, "salida": 1},  # Cra 27 (S)
            3: {"entrada": -1, "salida": 1},  # Av. Q. Seca (O)
            4: {"entrada": -1, "salida": 1}   # Boulevard: AHORA ENTRA POR DER (-1) / SALE POR IZQ (1)
        }

        if self.estado == "ENTRANDO" and estado_semaforo != "VERDE":
            if 255 < self.distancia_recta < 285:
                frenar = True

        if not frenar:
            for otro in vehiculos:
                if otro == self: continue
                dist = math.hypot(self.x - otro.x, self.y - otro.y)
                if dist < distancia_seguridad:
                    if self.estado == "ENTRANDO" and self.distancia_recta > otro.distancia_recta:
                        frenar = True; break

        self.velocidad = max(0, self.velocidad - 0.5) if frenar else min(self.vel_max, self.velocidad + 0.1)

        if self.estado == "ENTRANDO":
            self.distancia_recta -= self.velocidad
            rad = math.radians(ANGULOS_VIAS[self.av_idx])
            lado = CONFIG_VIAS[self.av_idx]["entrada"]
            off_val = (SEPARADOR/2 + ANCHO_CARRIL/2 + self.carril * ANCHO_CARRIL) * lado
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
            off_val = (SEPARADOR/2 + ANCHO_CARRIL/2 + self.carril * ANCHO_CARRIL) * lado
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
        pygame.draw.arc(p, color, (CENTRO[0]-r, CENTRO[1]-r, r*2, r*2), math.radians(a), math.radians(a+8), 1)

def dibujar_estructura(p):
    p.fill((45, 140, 60))
    for ang in ANGULOS_VIAS:
        rad = math.radians(ang)
        # Dibujo de calzadas
        for lado in [-1, 1]:
            off = lado * (ANCHO_CALZADA/2 + SEPARADOR/2)
            p1 = (CENTRO[0] + math.cos(rad+1.57)*(off-ANCHO_CALZADA/2), CENTRO[1] + math.sin(rad+1.57)*(off-ANCHO_CALZADA/2))
            p2 = (CENTRO[0] + math.cos(rad+1.57)*(off+ANCHO_CALZADA/2), CENTRO[1] + math.sin(rad+1.57)*(off+ANCHO_CALZADA/2))
            p3 = (p2[0] + math.cos(rad)*800, p2[1] + math.sin(rad)*800)
            p4 = (p1[0] + math.cos(rad)*800, p1[1] + math.sin(rad)*800)
            pygame.draw.polygon(p, (80, 80, 80), [p1, p2, p3, p4])

        # Líneas de carril
        for lado in [-1, 1]:
            mid_off = lado * (SEPARADOR/2 + ANCHO_CARRIL)
            for d in range(120, 700, 40):
                lx = CENTRO[0] + math.cos(rad)*d + math.cos(rad+1.57)*mid_off
                ly = CENTRO[1] + math.sin(rad)*d + math.sin(rad+1.57)*mid_off
                pygame.draw.line(p, (255, 255, 255), (lx, ly), (lx + math.cos(rad)*15, ly + math.sin(rad)*15), 1)

    # Rotonda
    pygame.gfxdraw.filled_circle(p, CENTRO[0], CENTRO[1], RADIO_EXTERNO, (80, 80, 80))
    dibujar_arco_punteado(p, RADIO_INTERNO + ANCHO_CARRIL, (200, 200, 200))
    dibujar_arco_punteado(p, RADIO_INTERNO + ANCHO_CARRIL*2, (200, 200, 200))
    pygame.gfxdraw.filled_circle(p, CENTRO[0], CENTRO[1], RADIO_INTERNO, (45, 140, 60))

    # --- SEMÁFOROS (no se dibujan en Prototipo 1 — sin semáforos) ---
    if PROTOTIPO_ACTIVO != 1:
        t_actual = pygame.time.get_ticks()
        colores_on = [(255, 0, 0), (255, 230, 0), (0, 255, 0)]
        colores_off = [(40, 0, 0), (40, 40, 0), (0, 40, 0)]
        esp = 14

        for i, ang in enumerate(ANGULOS_VIAS):
            rad = math.radians(ang)
            estado = obtener_estado_semaforo(i, t_actual)
            es_vertical = abs(math.sin(rad)) > abs(math.cos(rad))

            distancia_parada = 280
            off_lateral = (SEPARADOR / 2 + ANCHO_CARRIL * 2 + 25) * -1

            sx = CENTRO[0] + distancia_parada * math.cos(rad) - math.sin(rad) * off_lateral
            sy = CENTRO[1] + distancia_parada * math.sin(rad) + math.cos(rad) * off_lateral

            # 1. Dibujar el Cuerpo
            if i == 4: # Boulevard
                largo, ancho = 50, 20
                pts = [(-largo/2, -ancho/2), (largo/2, -ancho/2), (largo/2, ancho/2), (-largo/2, ancho/2)]
                vertices = [(sx + px*math.cos(rad) - py*math.sin(rad),
                             sy + px*math.sin(rad) + py*math.cos(rad)) for px, py in pts]
                pygame.draw.polygon(p, (15, 15, 15), vertices)
            else: # Normal
                an_c, al_c = (20, 50) if es_vertical else (50, 20)
                rect_c = pygame.Rect(0, 0, an_c, al_c)
                rect_c.center = (int(sx), int(sy))
                pygame.draw.rect(p, (15, 15, 15), rect_c, border_radius=5)

            # 2. Dibujar las Luces
            for idx in range(3):
                # idx 0: ROJO, idx 1: AMARILLO, idx 2: VERDE
                dist = (idx - 1) * esp

                # --- CASO 4: BOULEVARD (Diagonal) ---
                if i == 4:
                    lx = sx + (dist * math.cos(rad))
                    ly = sy + (dist * math.sin(rad))

                # --- CASO 1: AV. QUEBRADA SECA (E) - CORRECCIÓN DE CICLO ---
                elif i == 1:
                    lx = rect_c.centerx - dist
                    ly = rect_c.centery

                # --- CASO 0: CARRERA 27 (N) ---
                elif i == 0:
                    lx = rect_c.centerx
                    ly = rect_c.centery - dist

                # --- RESTO DE VÍAS (CRA 27 S Y Q. SECA O) - NO TOCAR ---
                else:
                    if es_vertical:
                        lx, ly = rect_c.centerx, rect_c.centery + dist
                    else:
                        lx, ly = rect_c.centerx + dist, rect_c.centery

                # LÓGICA DE ENCENDIDO
                activo = (idx == 0 and estado == "ROJO") or \
                         (idx == 1 and estado == "AMARILLO") or \
                         (idx == 2 and estado == "VERDE")

                # Dibujado físico
                color_foco = colores_on[idx] if activo else colores_off[idx]
                pygame.draw.circle(p, color_foco, (int(lx), int(ly)), 6)
                if activo:
                    pygame.draw.circle(p, (255, 255, 255), (int(lx), int(ly)), 2)
                
    # Nombres de vías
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



def dibujar_dashboard(p, flujo, rec, esp, cant):
    m_x, m_y, ancho = 660, 20, 220
    color_borde = (0, 180, 255)
    pygame.draw.rect(p, (10, 20, 30), (m_x, m_y, ancho, 240), border_radius=10)
    pygame.draw.rect(p, color_borde, (m_x, m_y, ancho, 240), 2, border_radius=10)
    
    f_tit = pygame.font.SysFont("Verdana", 10, bold=True)
    f_val = pygame.font.SysFont("Consolas", 14, bold=True)
    f_lab = pygame.font.SysFont("Verdana", 8, bold=True)

    p.blit(f_tit.render("MONITOR VIAL UDI", True, color_borde), (m_x + 15, m_y + 12))
    
    def item(label, valor, unidad, y):
        p.blit(f_lab.render(label, True, (150, 160, 170)), (m_x + 15, y))
        txt = f_val.render(f"{valor}", True, (255, 255, 255))
        p.blit(txt, (m_x + 15, y + 12))
        p.blit(f_lab.render(unidad, True, color_borde), (m_x + 15 + txt.get_width() + 4, y + 16))

    item("VEHÍCULOS", cant, "veh", m_y + 40)
    item("ESPERA", f"{esp:.1f}", "seg", m_y + 80)
    item("FLUJO", f"{flujo:.1f}", "v/m", m_y + 120)
    item("RECORRIDO", f"{rec:.1f}", "seg", m_y + 160)

    # Barra de saturación
    porcentaje = min(cant / 50, 1.0)
    pygame.draw.rect(p, (30, 40, 50), (m_x + 15, m_y + 200, 190, 8), border_radius=4)
    c_bar = (0, 255, 150) if porcentaje < 0.4 else (255, 255, 100) if porcentaje < 0.8 else (255, 50, 50)
    pygame.draw.rect(p, c_bar, (m_x + 15, m_y + 200, int(190 * porcentaje), 8), border_radius=4)
    
    txt_s = f_lab.render("TECLA 'S' PARA GUARDAR", True, (255, 200, 0))
    p.blit(txt_s, (m_x + (ancho - txt_s.get_width())//2, m_y + 220))

# ==============================================================================
# --- FUNCIÓN PRINCIPAL ---
# ==============================================================================
def guardar_metricas_csv(escenario_nombre, vehiculos_cont, espera, recorrido, tiempo_sim):
    # Esto busca la carpeta donde está tu archivo .py automáticamente
    directorio_actual = os.path.dirname(os.path.abspath(__file__))
    ruta_completa = os.path.join(directorio_actual, "reporte_simulacion_semaforos.csv")
    
    columnas = ["Fecha", "Escenario", "Vehiculos", "Espera Promedio", "Recorrido Promedio", "Tiempo Sim"]
    existe = os.path.isfile(ruta_completa)

    try:
        with open(ruta_completa, mode='a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            if not existe:
                writer.writerow(columnas)
            writer.writerow([datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), escenario_nombre, vehiculos_cont, f"{espera:.2f}", f"{recorrido:.2f}", f"{tiempo_sim:.2f}"])
        
        print(f"\n[ARCHIVO CREADO EN]: {ruta_completa}")
    except Exception as e:
        print(f"\n[ERROR]: {e}")

def main():
    pygame.init()

    print("\n--- CONFIGURACIÓN DE FLUJO VEHICULAR ---")
    for k, v in DATOS_ESCENARIOS.items():
        print(f"  {k}. {v['nombre']}")
    opcion = input("Seleccione la franja a simular (1, 2 o 3): ")
    if opcion not in DATOS_ESCENARIOS:
        opcion = "3"

    nombre_actual        = DATOS_ESCENARIOS[opcion]["nombre"]
    flujos_seleccionados = DATOS_ESCENARIOS[opcion]["flujos"]

    nombres_prototipos = {
        1: "P1-SinSemaforos",
        2: "P2-Intercalado",
        3: "P3-Pares"
    }
    pantalla = pygame.display.set_mode((ANCHO_VENTANA, ALTO_VENTANA))
    pygame.display.set_caption(f"Simulación [{nombres_prototipos[PROTOTIPO_ACTIVO]}]: {nombre_actual}")
    reloj = pygame.time.Clock()
    
    # Variables de métricas
    vehiculos = []
    v_pasados = 0
    t_inicio = pygame.time.get_ticks()
    suma_recorrido = 0
    suma_espera = 0

    ejecutando = True
    while ejecutando:
        reloj.tick(60)
        t_total_min = (pygame.time.get_ticks() - t_inicio) / 60000
        
        # Dashboard (cálculos en tiempo real)
        prom_rec = suma_recorrido / v_pasados if v_pasados > 0 else 0
        prom_esp = suma_espera / (len(vehiculos) + v_pasados) if (len(vehiculos) + v_pasados) > 0 else 0
        f_flujo = v_pasados / t_total_min if t_total_min > 0 else 0

        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                # GUARDADO FINAL AL CERRAR
                guardar_metricas_csv(nombre_actual, len(vehiculos), prom_esp, prom_rec, t_total_min)
                ejecutando = False
            
            # Tecla rápida 'S' para guardar sin cerrar
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_s:
                    guardar_metricas_csv(nombre_actual + "_Manual", len(vehiculos), prom_esp, prom_rec, t_total_min)

        # --- LÓGICA DE SIMULACIÓN ---
        for i, v_min in enumerate(flujos_seleccionados):
            if random.random() < (v_min / 3600):
                vehiculos.append(Vehiculo(i, random.randint(0, 1)))

        dibujar_estructura(pantalla)
        
        for v in vehiculos[:]:
            v.actualizar(vehiculos)
            v.dibujar(pantalla)
            
            if v.velocidad < 0.5:
                suma_espera += (1/60) # Acumula tiempo de espera (segundos)
                
            if v.estado == "SALIENDO" and v.distancia_recta > 750:
                v_pasados += 1
                suma_recorrido += (pygame.time.get_ticks()/1000.0) - v.t_entrada
                vehiculos.remove(v)

        dibujar_dashboard(pantalla, f_flujo, prom_rec, prom_esp, len(vehiculos))
        pygame.display.flip()

    pygame.quit()

if __name__ == "__main__":
    main()