import { expect, test } from '@playwright/test';

// Talla, IMC calculado, cintura y % de grasa: recorrido real contra la API y PostgreSQL, sólo con datos sintéticos.
const owner = { username: 'qa_e2e_owner', password: 'QA-E2E-owner-2026!' };
const suffix = Date.now().toString().slice(-6);
const patient = { first_name: 'QA Medidas', last_name: `Sintetico ${suffix}`, phone: `+120255${suffix.slice(-4)}`, email: `qa.medidas.${suffix}@example.test` };

async function login(page) {
  await page.goto('/');
  await page.getByLabel('Usuario').fill(owner.username);
  await page.getByLabel('Contraseña').fill(owner.password);
  await page.getByRole('button', { name: 'Iniciar sesión' }).click();
  await expect(page.getByRole('heading', { name: 'Pacientes', exact: true })).toBeVisible();
}

async function createConsultation(page, patientId, date) {
  const created = page.waitForResponse(response => response.url().includes(`/api/v1/patients/${patientId}/consultations/`) && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Consultas', exact: true }).click();
  await page.getByLabel('Fecha y hora de la consulta').fill(date);
  await page.getByRole('button', { name: 'Guardar consulta' }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  return (await response.json()).id;
}

async function saveMeasurement(page, consultationId, values) {
  await page.getByRole('button', { name: 'Mediciones', exact: true }).click();
  await page.getByLabel('Consulta').selectOption(consultationId);
  for (const [label, value] of Object.entries(values)) await page.getByLabel(label, { exact: true }).fill(value);
  const created = page.waitForResponse(response => response.url().includes(`/api/v1/consultations/${consultationId}/measurements/`) && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Guardar medición' }).click();
  return created;
}

test('registra talla, cintura y grasa, calcula el IMC y compara la evolución', async ({ page }) => {
  await login(page);
  await page.getByRole('button', { name: '+ Nuevo paciente' }).click();
  for (const [name, value] of Object.entries(patient)) await page.locator(`[name="${name}"]`).fill(value);
  const createdPatient = page.waitForResponse(response => response.url().endsWith('/api/v1/patients/') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Guardar paciente' }).click();
  const patientId = (await (await createdPatient).json()).id;
  await page.getByRole('button', { name: 'Abrir seguimiento nutricional' }).click();

  const first = await createConsultation(page, patientId, '2026-10-01T10:00');
  const second = await createConsultation(page, patientId, '2026-11-01T10:00');

  // Validación en la interfaz: no se envía nada y el foco va al campo con error.
  await page.getByRole('button', { name: 'Mediciones', exact: true }).click();
  await page.getByLabel('Consulta').selectOption(first);
  await page.getByLabel('Peso en kilogramos').fill('72');
  await page.getByLabel('Talla en centímetros').fill('300');
  await page.getByRole('button', { name: 'Guardar medición' }).click();
  await expect(page.getByText('La talla debe estar entre 40 y 250 cm.')).toBeVisible();
  await expect(page.getByLabel('Talla en centímetros')).toBeFocused();

  await page.getByLabel('Talla en centímetros').fill('170');
  await expect(page.getByText('IMC calculado: 24.9')).toBeVisible();
  expect((await saveMeasurement(page, first, { 'Circunferencia de cintura en centímetros': '90', 'Porcentaje de grasa corporal': '28' })).status()).toBe(201);
  expect((await saveMeasurement(page, second, { 'Peso en kilogramos': '70', 'Talla en centímetros': '170', 'Circunferencia de cintura en centímetros': '87.5' })).status()).toBe(201);

  // El servidor también rechaza valores fuera de rango.
  const rejected = await page.request.post(`/api/v1/consultations/${second}/measurements/`, {
    data: { weight_kg: '70.00', body_fat_pct: '90' },
    headers: { 'X-CSRFToken': (await page.context().cookies()).find(cookie => cookie.name === 'csrftoken')?.value || '' },
  });
  expect(rejected.status()).toBe(400);

  await page.getByRole('button', { name: 'Historial', exact: true }).click();
  await expect(page.getByText('Talla 170 cm · IMC 24.2 · Cintura 87.5 cm').first()).toBeVisible();
  await page.getByRole('button', { name: 'Resumen', exact: true }).click();
  await expect(page.getByText('Calculado con el último peso y la última talla registrados.')).toBeVisible();
  await page.screenshot({ path: 'test-results/medidas-resumen.png', fullPage: true });

  await page.getByRole('button', { name: 'Evolución', exact: true }).click();
  await page.getByLabel('Consulta').selectOption(second);
  const metrics = page.getByRole('table', { name: 'Otras medidas' });
  await expect(metrics.getByRole('row', { name: /Cintura/ })).toContainText('90 cm');
  await expect(metrics.getByRole('row', { name: /Cintura/ })).toContainText('-2.5 cm');
  await expect(metrics.getByRole('row', { name: /IMC/ })).toContainText('-0.7');
  await page.screenshot({ path: 'test-results/medidas-evolucion.png', fullPage: true });
});

test('H-17: la tabla de Consultas muestra la medición registrada', async ({ page }) => {
  await login(page);
  await page.getByPlaceholder('Nombre, teléfono o correo').fill(patient.email);
  await page.getByRole('button', { name: `Ver expediente de ${patient.first_name} ${patient.last_name}` }).click();
  await page.getByRole('button', { name: 'Abrir seguimiento nutricional' }).click();
  await page.getByRole('button', { name: 'Consultas', exact: true }).click();
  const row = page.locator('.history-table tbody tr').filter({ hasText: '01 nov 2026' });
  await expect(row).toContainText('70 kg');
  await expect(row).toContainText('Medición disponible');
});
