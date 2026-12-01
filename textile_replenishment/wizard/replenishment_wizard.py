from datetime import datetime, time, timedelta
import json
from urllib.error import HTTPError, URLError

import pytz
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..simulation import DEMO, compare_orders, simulate_order
from ..inventory_assistant import MODEL, explain_shortage, retrieve_policies


def _rupiah(amount):
    return f"Rp{amount:,}".replace(',', '.')


def _quantity(amount):
    return f'{amount:.3f}'.rstrip('0').rstrip('.')


class TextileReplenishmentWizard(models.TransientModel):
    _name = 'textile.replenishment.wizard'
    _description = 'Simulasi Pengisian Kembali Persediaan Tekstil'

    product_id = fields.Many2one(
        'product.product', string='Bahan baku', required=True,
        domain="[('is_storable', '=', True)]", default=lambda self: self._default_product(),
    )
    warehouse_id = fields.Many2one(
        'stock.warehouse', string='Gudang', required=True,
        default=lambda self: self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1),
    )
    start_date = fields.Date(string='Tanggal mulai', required=True, default=fields.Date.context_today)
    stock_limit_kg = fields.Integer(
        string='Batas stok (kg)', required=True, default=DEMO['stock_limit_kg'],
    )
    recommendation = fields.Char(string='Rekomendasi', readonly=True)
    results = fields.Html(string='Perbandingan alternatif', readonly=True)
    dashboard_data = fields.Text(string='Dashboard persediaan', readonly=True)
    home_question = fields.Text(string='Pertanyaan')
    home_answer = fields.Html(string='Jawaban dan sumber', readonly=True)
    home_suggestion_1 = fields.Char(readonly=True)
    home_suggestion_2 = fields.Char(readonly=True)

    def _default_product(self):
        return self.env['product.product'].search([
            ('default_code', '=', DEMO['material_code']),
            ('is_storable', '=', True),
            ('company_id', 'in', [False, self.env.company.id]),
        ], limit=1)

    @api.constrains('stock_limit_kg')
    def _check_stock_inputs(self):
        for wizard in self:
            if wizard.stock_limit_kg <= 0:
                raise ValidationError(_("Batas stok harus lebih dari 0 kg."))

    @api.onchange('product_id', 'warehouse_id', 'start_date', 'stock_limit_kg')
    def _clear_results(self):
        self.recommendation = False
        self.results = False
        self.dashboard_data = False
        self.home_answer = False
        self.home_suggestion_1 = False
        self.home_suggestion_2 = False

    def write(self, values):
        if {'product_id', 'warehouse_id', 'start_date', 'stock_limit_kg'}.intersection(values):
            values = {**values, 'recommendation': False, 'results': False, 'dashboard_data': False,
                      'home_answer': False, 'home_suggestion_1': False, 'home_suggestion_2': False}
        return super().write(values)

    def action_use_first_suggestion(self):
        self.ensure_one()
        self.write({'home_question': self.home_suggestion_1 or self.home_question})
        return self._reopen_form()

    def action_use_second_suggestion(self):
        self.ensure_one()
        self.write({'home_question': self.home_suggestion_2 or self.home_question})
        return self._reopen_form()

    def action_simulate(self):
        self.ensure_one()
        opening, schedule, references = self._read_inventory_plan()
        projection = simulate_order(0, opening, self.stock_limit_kg, schedule)
        alternatives, baseline, selected = compare_orders(opening, self.stock_limit_kg, schedule)

        if selected is None:
            recommendation = _("Belum ada alternatif yang memenuhi kebutuhan dan batas stok.")
        elif not baseline['feasible']:
            recommendation = _(
                "Pesan %(quantity)s kg. Alternatif acuan %(baseline)s kg tidak layak.",
                quantity=selected['order_kg'], baseline=baseline['order_kg'],
            )
        elif selected == baseline:
            recommendation = _("Pertahankan alternatif acuan %(quantity)s kg.", quantity=baseline['order_kg'])
        else:
            recommendation = _("Pesan %(quantity)s kg. Biaya simulasi turun %(savings)s.",
                               quantity=selected['order_kg'],
                               savings=_rupiah(baseline['cost_idr'] - selected['cost_idr']))

        sources = Markup('<p><strong>Stok fisik awal Odoo:</strong> {} kg.</p>'
                         '<p><strong>Sumber kebutuhan:</strong> {}.<br/>'
                         '<strong>Sumber penerimaan:</strong> {}.</p>').format(
            _quantity(opening), ', '.join(references['demand']) or 'Tidak ada',
            ', '.join(references['scheduled_receipt']) or 'Tidak ada',
        )
        self.write({'recommendation': recommendation,
                    'dashboard_data': self._dashboard_data(opening, projection, alternatives),
                    'results': sources + self._render_projection(projection) + self._render_results(alternatives)})
        return self._reopen_form()

    def _reopen_form(self):
        return {
            'type': 'ir.actions.act_window',
            'name': self._description,
            'res_model': self._name,
            'res_id': self.id,
            'views': [(self.env.ref('textile_replenishment.view_replenishment_form').id, 'form')],
            'target': 'current',
        }

    def _read_inventory_plan(self, *, require_demand=True):
        company = self.env.company
        product = self.product_id
        warehouse = self.warehouse_id
        if warehouse.company_id != company or (product.company_id and product.company_id != company):
            raise ValidationError(_("Pilih bahan dan gudang dari perusahaan yang aktif."))
        if not product.is_storable or product.uom_id != self.env.ref('uom.product_uom_kgm'):
            raise ValidationError(_("Pilih bahan baku dengan Track Inventory aktif dan satuan kg."))
        if warehouse.manufacture_steps != 'mrp_one_step':
            raise ValidationError(_("Uji beta ini menggunakan gudang dengan manufaktur satu langkah."))
        if self.start_date < fields.Date.context_today(self):
            raise ValidationError(_("Tanggal mulai harus hari ini atau setelahnya."))

        start = self.start_date
        end = start + timedelta(days=len(DEMO['daily_demand_kg']))
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        cutoff = tz.localize(datetime.combine(end, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
        location = warehouse.lot_stock_id
        product_domain = [('product_id', '=', product.id), ('company_id', '=', company.id)]
        storage_domain = [('location_id', 'child_of', location.id), ('location_id.usage', '=', 'internal')]
        quants = self.env['stock.quant'].search(product_domain + storage_domain + [('owner_id', '=', False)])
        opening = sum(quants.mapped('quantity'))
        if opening < 0:
            raise ValidationError(_("Stok fisik negatif. Periksa catatan stok bahan di gudang tersebut."))

        open_domain = product_domain + [('state', 'not in', ('draft', 'cancel', 'done')), ('date', '<', cutoff)]
        moves = self.env['stock.move']
        demand_moves = moves.search(open_domain + storage_domain + [('raw_material_production_id', '!=', False)])
        incoming_moves = moves.search(open_domain + [
            ('picking_type_id.code', '=', 'incoming'), ('location_id.usage', '=', 'supplier'),
            ('location_dest_id', 'child_of', location.id), ('location_dest_id.usage', '=', 'internal'),
        ])
        if require_demand and not demand_moves:
            raise ValidationError(_("Belum ada kebutuhan komponen dari pesanan produksi terkonfirmasi dalam periode ini. "
                                    "Periksa produk, gudang, dan jadwal mulai pesanan produksi."))

        days = {start + timedelta(days=offset): {'date': start + timedelta(days=offset),
                                                 'demand': 0, 'scheduled_receipt': 0}
                for offset in range((end - start).days)}
        for kind, records in [('demand', demand_moves), ('scheduled_receipt', incoming_moves)]:
            for move in records:
                day = max(start, fields.Datetime.context_timestamp(self.with_context(tz=tz.zone), move.date).date())
                quantity = move.product_uom._compute_quantity(move.product_uom_qty, product.uom_id, round=False)
                days[day][kind] += quantity
        return opening, list(days.values()), {
            'demand': demand_moves.mapped('raw_material_production_id.name'),
            'scheduled_receipt': incoming_moves.mapped('picking_id.name'),
        }

    def explain_dashboard_alert(self, selected_date, question=None):
        return self._explain_inventory(selected_date, question)

    def action_ask_home(self):
        self.ensure_one()
        self.check_access('write')
        if not self.home_question or not self.home_question.strip():
            raise UserError(_("Tulis pertanyaan terlebih dahulu."))
        result = self._explain_inventory(None, self.home_question)
        sources = Markup('').join(Markup('<li><strong>{}</strong> — {}<br/>{}</li>').format(
            item['id'], item['title'], item['excerpt'],
        ) for item in result['policies'])
        suggestions = Markup('').join(Markup('<li>{}</li>').format(question)
                                     for question in result['suggestions'])
        answer = Markup('<p><strong>Pertanyaan</strong><br/>{}</p><p style="white-space: pre-wrap">{}</p>').format(
            result['question'], result['answer'],
        )
        if sources:
            answer += Markup('<h5>SOP sintetis yang ditemukan</h5><ul>{}</ul>').format(sources)
        if suggestions:
            answer += Markup('<h5>Pertanyaan lanjutan dari AI</h5><ol>{}</ol>').format(suggestions)
        first, second = (result['suggestions'] + [False, False])[:2]
        self.write({
            'home_answer': answer,
            'home_suggestion_1': first,
            'home_suggestion_2': second,
        })
        return self._reopen_form()

    def _explain_inventory(self, selected_date, question):
        self.ensure_one()
        self.check_access('read')
        if question is not None:
            if not isinstance(question, str) or not question.strip() or len(question) > 500:
                raise UserError(_("Isi pertanyaan dengan 1 sampai 500 karakter."))
            question = question.strip()
        if selected_date is None:
            opening, schedule, references = self._read_inventory_plan(require_demand=False)
        else:
            opening, schedule, references = self._read_inventory_plan()
        projection = simulate_order(0, opening, self.stock_limit_kg, schedule)
        row = next((day for day in projection['daily']
                    if str(day['date']) == selected_date and day['shortage'] > 0), None)
        if selected_date is not None and row is None:
            raise UserError(_("Peringatan sudah berubah. Jalankan ulang simulasi."))
        alternatives, _baseline, recommended = compare_orders(opening, self.stock_limit_kg, schedule)
        policies = retrieve_policies(question or '') or retrieve_policies(
            'kekurangan komponen produksi stok biaya pemesanan kapasitas kelayakan',
        )
        facts = {
            'bahan_baku': self.product_id.display_name,
            'gudang': self.warehouse_id.display_name,
            'stok_awal_kg': float(opening),
            'batas_stok_kg': self.stock_limit_kg,
            'dokumen_dalam_periode': references,
            'opsi': [{'pesan_kg': item['order_kg'], 'biaya_rp': item['cost_idr'],
                     'layak': item['feasible'], 'stok_puncak_kg': float(item['peak_kg'])}
                    for item in alternatives],
            'rekomendasi_kg': recommended['order_kg'] if recommended else None,
            'hari_tiba_tambahan': DEMO['receipt_day'],
        }
        if row is not None:
            facts.update({
                'tanggal_alert': selected_date,
                'kebutuhan_kg': float(row['demand']),
                'penerimaan_pada_tanggal_kg': float(row['scheduled_receipt']),
                'kekurangan_kg': float(row['shortage']),
                'stok_tersedia_sebelum_konsumsi_kg': float(row['demand'] - row['shortage']),
            })
        else:
            facts['proyeksi_tanpa_pesanan_tambahan'] = [{
                'tanggal': str(day['date']),
                'kebutuhan_kg': float(day['demand']),
                'penerimaan_kg': float(day['scheduled_receipt']),
                'stok_akhir_kg': float(day['stock']),
                'kekurangan_kg': float(day['shortage']),
            } for day in projection['daily']]
            if projection['feasible']:
                facts['rekomendasi_kg'] = 0
                facts['keputusan'] = 'Tidak perlu pesanan tambahan pada proyeksi ini.'
        try:
            if selected_date is None:
                answer, suggestions = explain_shortage(facts, policies, question, follow_ups=True)
            else:
                answer = explain_shortage(facts, policies, question)
                suggestions = []
        except TimeoutError as error:
            raise UserError(_("Ollama terlalu lama merespons. Coba jalankan model %(model)s "
                              "dari terminal terlebih dahulu, lalu kirim ulang pertanyaan.", model=MODEL)) from error
        except HTTPError as error:
            if error.code == 404:
                raise UserError(_("Model %(model)s tidak ditemukan. Jalankan ollama pull %(model)s.",
                                  model=MODEL)) from error
            raise UserError(_("Ollama gagal memproses permintaan (HTTP %(status)s). Periksa log Ollama.",
                              status=error.code)) from error
        except URLError as error:
            raise UserError(_("Odoo tidak bisa terhubung ke Ollama di 127.0.0.1:11434. "
                              "Pastikan Ollama sedang berjalan.")) from error
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise UserError(_("Ollama tidak mengirim jawaban yang lengkap. Periksa log Ollama lalu coba lagi.")) from error
        return {'answer': answer, 'policies': policies, 'model': MODEL,
                'question': question, 'suggestions': suggestions}

    def _dashboard_data(self, opening, projection, alternatives):
        days = projection['daily']
        return json.dumps({
            'opening': float(opening),
            'stockLimit': self.stock_limit_kg,
            'demandTotal': float(sum(row['demand'] for row in days)),
            'receiptTotal': float(sum(row['scheduled_receipt'] for row in days)),
            'shortageDays': projection['stockout_days'],
            'dates': [str(row['date']) for row in days],
            'demand': [float(row['demand']) for row in days],
            'receipts': [float(row['scheduled_receipt']) for row in days],
            'shortages': [float(row['shortage']) for row in days],
            'stocks': [{'label': 'Tanpa pesanan tambahan', 'values': [float(row['stock']) for row in days]}]
                      + [{'label': f"Pesan {option['order_kg']} kg",
                          'values': [float(row['stock']) for row in option['daily']]}
                         for option in alternatives],
        })

    def _render_projection(self, projection):
        first_shortage = next((row for row in projection['daily'] if row['shortage'] > 0), None)
        alerts = []
        if first_shortage:
            alerts.append(Markup('<li>Kekurangan pertama pada {} sebesar {} kg.</li>').format(
                first_shortage['date'], _quantity(first_shortage['shortage']),
            ))
        if projection['over_capacity_kg'] > 0:
            alerts.append(Markup('<li>Stok puncak melampaui batas sebesar {} kg.</li>').format(
                _quantity(projection['over_capacity_kg']),
            ))
        indicator = (
            Markup('<div class="alert alert-warning" role="alert"><strong>Peringatan dini</strong>'
                   '<ul class="mb-0">{}</ul></div>').format(Markup('').join(alerts))
            if alerts else Markup('<p>Proyeksi memenuhi kebutuhan dan batas stok.</p>')
        )
        rows = [Markup('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>').format(
            row['date'], _quantity(row['demand']), _quantity(row['scheduled_receipt']),
            _quantity(row['stock']), _quantity(row['shortage']),
        ) for row in projection['daily']]
        return Markup(
            '<h4>Proyeksi tanpa pemesanan tambahan</h4>{}'
            '<table class="table table-sm"><thead><tr><th>Tanggal</th><th>Kebutuhan MO (kg)</th>'
            '<th>Penerimaan Odoo (kg)</th><th>Stok akhir (kg)</th><th>Kekurangan (kg)</th>'
            '</tr></thead><tbody>{}</tbody></table><h4>Perbandingan alternatif pemesanan</h4>'
        ).format(indicator, Markup('').join(rows))

    def _render_results(self, alternatives):
        summary_rows = []
        daily_rows = []
        for row in alternatives:
            summary_rows.append(Markup(
                '<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td>'
                '<td>{}</td><td>{}</td><td>{}</td></tr>'
            ).format(row['order_kg'], row['stockout_days'], _quantity(row['shortage_kg']),
                     _quantity(row['peak_kg']), _quantity(row['over_capacity_kg']),
                     _rupiah(row['cost_idr']), _('Ya') if row['feasible'] else _('Tidak')))
            for day in row['daily']:
                daily_rows.append(Markup(
                    '<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'
                ).format(row['order_kg'], day['date'], _quantity(day['demand']),
                         _quantity(day['scheduled_receipt']), _quantity(day['simulated_receipt']),
                         _quantity(day['stock']), _quantity(day['shortage'])))

        return Markup(
            '<table class="table table-sm"><thead><tr><th>Pesan (kg)</th><th>Hari stockout</th>'
            '<th>Kekurangan (kg)</th><th>Stok puncak (kg)</th><th>Kelebihan kapasitas (kg)</th>'
            '<th>Biaya total</th><th>Layak</th></tr></thead>'
            '<tbody>{}</tbody></table>'
            '<h4>Rincian harian</h4>'
            '<table class="table table-sm"><thead><tr><th>Pesan (kg)</th><th>Tanggal</th>'
            '<th>Kebutuhan MO (kg)</th><th>Penerimaan Odoo (kg)</th>'
            '<th>Penerimaan simulasi (kg)</th><th>Stok akhir (kg)</th>'
            '<th>Kekurangan (kg)</th></tr></thead><tbody>{}</tbody></table>'
        ).format(Markup('').join(summary_rows), Markup('').join(daily_rows))
