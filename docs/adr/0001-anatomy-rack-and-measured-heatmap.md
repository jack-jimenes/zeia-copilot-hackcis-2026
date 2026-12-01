# 0001 — Bastidor isométrico unificado (`anatomy`) y Mapa de Calor solo sobre evidencia medida

Reemplazamos la doble vista de edificio en Infraestructura CAD (`IsometricBuilding` + `BuildingCutaway`) por un único bastidor isométrico de bandejas deslizables construido sobre el motor de proyección `wheresryan22/anatomy` (`iso-kit.ts`, sombreado en cuatro tonos y orden de pintor real), restringiendo el acento térmico rojo/ámbar exclusivamente a niveles, tableros y circuitos con telemetría medida real.

## Considered Options

- **Mantener dos vistas de edificio apiladas (`IsometricBuilding` + `BuildingCutaway`):** descartado porque duplicaba el mismo concepto en pantalla, recortaba a 8 pisos y fragmentaba la selección del gerente.
- **Pintar el mapa de calor en todos los circuitos usando heurísticas o potencia de diseño (`capacidad_plano`):** descartado porque viola la separación estricta entre evidencia medida (`AUDITADO`) y capacidad nominal de plano o cargas sin submedidor (`RNF-03` y principio *Truth* de `anatomy`).
- **Losas planas flotantes con etiquetas incrustadas:** descartado por generar ruido visual y romper la legibilidad cuando un plano real supera los 8–10 niveles y 50 tableros.

## Consequences

- `ExecutiveInfrastructure.tsx` y `FloorExplorer` comparten un único modelo normalizado de **Niveles**, **Tableros**, **Circuitos**, **Cargas** y **Rótulos por revisar** (sin recortar pisos ni ocultar el compartimento `Nivel por confirmar`).
- `BuildingCutaway.tsx` se preserva intacto únicamente en `LegacyBuildingExplorer` para compatibilidad con sedes históricas heredadas.
- Todo circuito sin medidor vinculado se distingue visualmente como **Potencia de Diseño** (acento técnico frío cuando tiene `capacidad_plano`) o **Sin submedidor** (tono arquitectónico neutro), evitando falsas alertas térmicas.
