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
  await page.getByRole('dialog').getByRole('button', { name: 'Comenzar' }).click();
  await expect(page.getByRole('heading', { name: 'Pacientes', exact: true })).toBeVisible();
}

async function createConsultation(page, patientId, date) {
  const created = page.waitForResponse(response => response.url().includes(`/api/v1/patients/${patientId}/consultations/`) && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Consultas', exact: true }).click();
  await page.getByRole('button', { name: 'Registrar consulta' }).click();
  await page.getByLabel('Fecha y hora de la consulta').fill(date);
  await page.getByRole('button', { name: 'Guardar consulta' }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  const id = (await response.json()).id;
  // Registrar una consulta abre Mediciones con esa consulta elegida y el foco en el peso.
  await expect(page.getByText('Consulta registrada. Ahora registra sus mediciones.')).toBeVisible();
  await expect(page.getByLabel('Fecha de la consulta')).toHaveValue(id);
  await expect(page.getByLabel('Peso en kilogramos')).toBeFocused();
  return id;
}

async function fillAndSave(page, values, button = 'Guardar medición') {
  for (const [label, value] of Object.entries(values)) await page.getByLabel(label, { exact: true }).fill(value);
  const saved = page.waitForResponse(response => response.url().includes('/measurements/') && ['POST', 'PATCH'].includes(response.request().method()));
  await page.getByRole('button', { name: button }).click();
  return saved;
}

test('registra talla, cintura y grasa, calcula el IMC, lista y edita mediciones', async ({ page }) => {
  await login(page);
  await page.getByRole('button', { name: '+ Nuevo paciente' }).click();
  for (const [name, value] of Object.entries(patient)) await page.locator(`[name="${name}"]`).fill(value);
  const createdPatient = page.waitForResponse(response => response.url().endsWith('/api/v1/patients/') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Guardar paciente' }).click();
  const patientId = (await (await createdPatient).json()).id;
  await page.getByRole('button', { name: 'Abrir seguimiento nutricional' }).click();

  await createConsultation(page, patientId, '2026-10-01T10:00');
  // Validación en la interfaz: no se envía nada y el foco va al campo con error.
  await page.getByLabel('Peso en kilogramos').fill('72');
  await page.getByLabel('Talla en centímetros').fill('300');
  await page.getByRole('button', { name: 'Guardar medición' }).click();
  await expect(page.getByText('La talla debe estar entre 40 y 250 cm.')).toBeVisible();
  await expect(page.getByLabel('Talla en centímetros')).toBeFocused();
  await page.getByLabel('Talla en centímetros').fill('170');
  await expect(page.getByText('IMC calculado: 24.9')).toBeVisible();
  expect((await fillAndSave(page, { 'Circunferencia de cintura en centímetros': '90', 'Porcentaje de grasa corporal': '28' })).status()).toBe(201);
  await expect(page.getByText('Medición guardada correctamente.')).toBeVisible();

  const second = await createConsultation(page, patientId, '2026-11-01T10:00');
  expect((await fillAndSave(page, { 'Peso en kilogramos': '70', 'Talla en centímetros': '170', 'Circunferencia de cintura en centímetros': '87.5' })).status()).toBe(201);

  // La lista muestra todas las mediciones con la fecha de su consulta, no la fecha de registro.
  const table = page.locator('.measurements-table table');
  await expect(table.locator('tbody tr')).toHaveCount(2);
  await expect(table.locator('tbody tr').nth(0)).toContainText('01 nov 2026');
  await expect(table.locator('tbody tr').nth(1)).toContainText('01 oct 2026');
  await expect(table).not.toContainText('Registrada');
  await page.screenshot({ path: 'test-results/mediciones-lista.png', fullPage: true });

  // Editar la medición del 1 de octubre.
  await page.getByRole('button', { name: /Editar medición del 01 oct 2026/ }).click();
  await expect(page.getByRole('heading', { name: 'Editar medición' })).toBeVisible();
  await expect(page.getByLabel('Peso en kilogramos')).toHaveValue('72');
  const edited = await fillAndSave(page, { 'Peso en kilogramos': '71' }, 'Guardar cambios');
  expect(edited.status()).toBe(200);
  await expect(page.getByText('Cambios guardados correctamente.')).toBeVisible();
  await expect(table.locator('tbody tr').nth(1)).toContainText('71 kg');

  // El servidor también rechaza valores fuera de rango.
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'csrftoken')?.value || '';
  const rejected = await page.request.post(`/api/v1/consultations/${second}/measurements/`, { data: { weight_kg: '70.00', body_fat_pct: '90' }, headers: { 'X-CSRFToken': csrf } });
  expect(rejected.status()).toBe(400);

  await page.getByRole('button', { name: 'Resumen', exact: true }).click();
  await expect(page.getByText('Calculado con el último peso y la última talla registrados.')).toBeVisible();
  await page.getByRole('button', { name: 'Evolución', exact: true }).click();
  await page.getByLabel('Consulta').selectOption(second);
  const metrics = page.getByRole('table', { name: 'Otras medidas' });
  await expect(metrics.getByRole('row', { name: /Cintura/ })).toContainText('-2.5 cm');
  await expect(metrics.getByRole('row', { name: /IMC/ })).toContainText('24.6');
  await expect(metrics.getByRole('row', { name: /IMC/ })).toContainText('-0.4');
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
