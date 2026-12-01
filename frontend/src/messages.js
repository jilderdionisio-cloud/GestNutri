export const WEIGHT_MIN_KG = 1;
export const WEIGHT_MAX_KG = 400;

// Medidas opcionales: [mínimo, máximo] y claves de mensaje. Deben coincidir con MEASURE_RANGES del backend.
export const OPTIONAL_MEASURES = {
  height_cm: { min: 40, max: 250, notNumber: 'height.notNumber', outOfRange: 'height.outOfRange' },
  waist_cm: { min: 30, max: 250, notNumber: 'waist.notNumber', outOfRange: 'waist.outOfRange' },
  body_fat_pct: { min: 2, max: 75, notNumber: 'bodyFat.notNumber', outOfRange: 'bodyFat.outOfRange' },
};

export const messages = {
  'login.invalid': 'Usuario o contraseña incorrectos.',
  'login.usernameRequired': 'Escribe tu usuario.',
  'login.passwordRequired': 'Escribe tu contraseña.',
  'field.required': 'Completa este campo.',
  'weight.notNumber': 'Escribe el peso con números, por ejemplo 68.5.',
  'weight.outOfRange': 'El peso debe estar entre 1 y 400 kg.',
  'height.notNumber': 'Escribe la talla en centímetros, por ejemplo 165.5.',
  'height.outOfRange': 'La talla debe estar entre 40 y 250 cm.',
  'waist.notNumber': 'Escribe la cintura en centímetros, por ejemplo 82.5.',
  'waist.outOfRange': 'La cintura debe estar entre 30 y 250 cm.',
  'bodyFat.notNumber': 'Escribe el porcentaje de grasa con números, por ejemplo 24.5.',
  'bodyFat.outOfRange': 'El porcentaje de grasa debe estar entre 2 y 75 %.',
  'measurement.duplicate': 'Esta consulta ya tiene una medición.',
  'document.invalidType': 'Sube un archivo PDF, PNG o JPG.',
  'document.tooLarge': 'El archivo supera el límite de 10 MiB.',
  'network.loadError': 'No pudimos cargar esta información.',
};
