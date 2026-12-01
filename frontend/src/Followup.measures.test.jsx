import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({ followup: vi.fn(), evolution: vi.fn(), measurements: vi.fn(), notes: vi.fn(), createConsultation: vi.fn(), createMeasurement: vi.fn(), createNote: vi.fn(), uploadDocument: vi.fn(), documentDownload: vi.fn() }));
vi.mock('./data-client.js', () => ({ apiMode: true, client: api }));
import Followup from './Followup.jsx';

const patient = { id: 'patient-medidas', first_name: 'Paciente', last_name: 'Ficticio' };
const measured = { id: 'consulta-medida', occurred_at: '2026-10-01T12:00:00Z', measurement: { weight_kg: '70.00', height_cm: '175.0', bmi: '22.9', waist_cm: '82.5', body_fat_pct: '21.4' } };
const pending = { id: 'consulta-nueva', occurred_at: '2026-11-01T12:00:00Z', measurement: null };
const summary = { consultations: 2, measurements: 1, latest_weight_kg: '70.00', latest_height_cm: '175.0', latest_bmi: '22.9', latest_waist_cm: '82.5', latest_body_fat_pct: '21.4' };

function response(section) {
  if (section === 'consultations' || section === 'history') return Promise.resolve({ results: [pending, measured], count: 2 });
  if (section === 'summary') return Promise.resolve(summary);
  if (section === 'documents') return Promise.resolve([]);
  return Promise.resolve({ results: [] });
}

beforeEach(() => {
  vi.clearAllMocks();
  api.followup.mockImplementation((_id, section) => response(section));
  api.measurements.mockResolvedValue({ results: [] });
  api.notes.mockResolvedValue({ results: [] });
  api.evolution.mockResolvedValue({ status: 'decrease', previous_weight_kg: '72.00', current_weight_kg: '70.00', delta_kg: '-2.00', metrics: { height_cm: { previous: '175.0', current: '175.0', delta: '0.0' }, bmi: { previous: '23.5', current: '22.9', delta: '-0.6' }, waist_cm: { previous: '85.0', current: '82.5', delta: '-2.5' }, body_fat_pct: { previous: null, current: '21.4', delta: null } } });
  api.createMeasurement.mockResolvedValue({ id: 'm-nueva' });
});
afterEach(() => cleanup());

async function openMeasurements(user) {
  render(<Followup patient={patient} onBack={() => {}} />);
  await screen.findAllByText(/Talla 175 cm/);
  await user.click(screen.getByRole('button', { name: 'Mediciones', exact: true }));
  await waitFor(() => expect(screen.getByLabelText('Consulta').value).toBe('consulta-nueva'));
}

describe('medidas antropométricas', () => {
  it('muestra talla, IMC, cintura y grasa en el historial y en el resumen', async () => {
    const user = userEvent.setup();
    render(<Followup patient={patient} onBack={() => {}} />);
    expect((await screen.findAllByText('Talla 175 cm · IMC 22.9 · Cintura 82.5 cm · Grasa corporal 21.4 %')).length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: 'Resumen', exact: true }));
    expect(await screen.findByText('Calculado con el último peso y la última talla registrados.')).toBeTruthy();
    expect(screen.getAllByText('22.9').length).toBeGreaterThan(0);
  });

  it('envía las medidas opcionales y muestra el IMC calculado mientras se escribe', async () => {
    const user = userEvent.setup();
    await openMeasurements(user);
    await user.type(screen.getByLabelText('Peso en kilogramos'), '68,5');
    await user.type(screen.getByLabelText('Talla en centímetros'), '170');
    expect(screen.getByText('IMC calculado: 23.7')).toBeTruthy();
    await user.type(screen.getByLabelText('Circunferencia de cintura en centímetros'), '80.5');
    await user.click(screen.getByRole('button', { name: 'Guardar medición' }));
    await waitFor(() => expect(api.createMeasurement).toHaveBeenCalledWith('consulta-nueva', { weight_kg: '68.5', height_cm: '170', waist_cm: '80.5' }));
  });

  it('valida los rangos sin enviar y lleva el foco al primer campo con error', async () => {
    const user = userEvent.setup();
    await openMeasurements(user);
    await user.type(screen.getByLabelText('Peso en kilogramos'), '70');
    await user.type(screen.getByLabelText('Talla en centímetros'), '300');
    await user.type(screen.getByLabelText('Porcentaje de grasa corporal'), 'mucho');
    await user.click(screen.getByRole('button', { name: 'Guardar medición' }));
    expect(await screen.findByText('La talla debe estar entre 40 y 250 cm.')).toBeTruthy();
    expect(screen.getByText('Escribe el porcentaje de grasa con números, por ejemplo 24.5.')).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByLabelText('Talla en centímetros'));
    expect(api.createMeasurement).not.toHaveBeenCalled();
  });

  it('muestra el error del servidor junto a la medida que lo causó', async () => {
    const user = userEvent.setup();
    api.createMeasurement.mockRejectedValue(Object.assign(new Error('400'), { status: 400, data: { waist_cm: ['La cintura debe estar entre 30 y 250 cm.'] } }));
    await openMeasurements(user);
    await user.type(screen.getByLabelText('Peso en kilogramos'), '70');
    await user.type(screen.getByLabelText('Circunferencia de cintura en centímetros'), '95');
    await user.click(screen.getByRole('button', { name: 'Guardar medición' }));
    expect(await screen.findByText('La cintura debe estar entre 30 y 250 cm.')).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText('Circunferencia de cintura en centímetros')));
  });

  it('compara las otras medidas en la evolución', async () => {
    const user = userEvent.setup();
    render(<Followup patient={patient} onBack={() => {}} />);
    await screen.findAllByText(/Talla 175 cm/);
    await user.click(screen.getByRole('button', { name: 'Evolución', exact: true }));
    const table = await screen.findByRole('table', { name: 'Otras medidas' });
    expect(table.textContent).toContain('Cintura85 cm82.5 cm-2.5 cm');
    expect(table.textContent).toContain('Grasa corporalSin dato21.4 %No disponible');
  });
});
