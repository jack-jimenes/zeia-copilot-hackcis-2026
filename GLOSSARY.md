# FisiOps · Zeia Copilot

Lenguaje ubicuo para la auditoría energética ejecutiva, la topología eléctrica por niveles y la consola gerencial de ahorro.

## Infraestructura Eléctrica

**Sede**:
Un local físico operado por la empresa (por ejemplo, una tienda retail) que agrupa sus recibos, su plano eléctrico, su histórico de mediciones y su estado IoT en vivo.
_Avoid_: Sucursal, tienda, proyecto, sitio

**Nivel**:
Una planta física del edificio de una **Sede** (`Sótano 2`, `Piso 1`, `Azotea`), más el estado explícito `Nivel por confirmar` para equipos cuya planta aún no figura en el plano.
_Avoid_: Piso suelto, capa, bloque, sección

**Tablero**:
Un equipo de distribución eléctrica (por ejemplo, `TG-TR1`, `TD-A2`) ubicado en un **Nivel** que alimenta a uno o varios **Circuitos** o tableros secundarios.
_Avoid_: Panel, caja, nodo tablero

**Circuito**:
Una línea o salida eléctrica específica que parte de un **Tablero** hacia una **Carga** o hacia otro **Tablero**; puede contar con telemetría medida, **Potencia de Diseño** o estar en reserva.
_Avoid_: Nodo, cable, ramal, hilo

**Carga**:
Un ambiente operativo o equipo físico (por ejemplo, sala de ventas, chiller, escalera eléctrica) alimentado por uno o más **Circuitos**.
_Avoid_: Nodo carga, zona genérica, item

**Rótulo por revisar**:
Un texto extraído de un plano CAD cuya asignación a un **Nivel** o **Tablero** es ambigua y requiere confirmación manual para pasar a formar parte del mapa operativo.
_Avoid_: Pendiente, error de parser, huérfano

## Medición y Evidencia Térmica

**Mapa de Calor**:
Representación visual que resalta con acento térmico calibrado únicamente los **Niveles**, **Tableros** y **Circuitos** con gasto o demanda medida real (como picos en Hora Punta o consumo de madrugada).
_Avoid_: Semáforo arbitrario, color decorativo

**Potencia de Diseño**:
Capacidad eléctrica nominal en kW indicada en el plano unifilar para un **Circuito**; sirve como referencia de capacidad instalada, no como consumo real medido.
_Avoid_: Consumo real, demanda medida

**Sin submedidor**:
Porción del consumo o **Circuito** presente en el plano o en el medidor principal que no tiene medición individual propia y se reporta explícitamente sin atribuirla a un **Nivel** o **Carga** para evitar doble conteo.
_Avoid_: Pérdida desconocida, estimado oculto

## Acceso y Demostración

**Cuenta Demo**:
Una cuenta dedicada marcada en base de datos para exploración en un clic con una **Sede** pre-cargada y protegida contra eliminación destructiva.
_Avoid_: Usuario de prueba, cuenta personal
