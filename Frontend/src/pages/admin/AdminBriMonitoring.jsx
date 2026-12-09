import { useState, useEffect, useCallback } from 'react';
import axiosInstance from '../../api/axiosInstance';
import {
  FaShieldAlt,
  FaCheckCircle,
  FaTimesCircle,
  FaExclamationTriangle,
  FaSyncAlt,
  FaUniversity,
  FaQrcode,
  FaSearch,
  FaReceipt,
  FaClock,
  FaSpinner,
  FaKey,
} from 'react-icons/fa';

const getDefaultYesterday = () => {
  const d = new Date();
  d.setDate(d.getDate() - 1);
  return d.toISOString().slice(0, 10);
};

export default function AdminBriMonitoring() {
  const [configStatus, setConfigStatus] = useState(null);
  const [logs, setLogs] = useState([]);
  const [loadingInit, setLoadingInit] = useState(true);
  const [activeTab, setActiveTab] = useState('logs'); // 'logs' | 'report' | 'manage' | 'sandbox'

  // Filter Log
  const [logSearch, setLogSearch] = useState('');
  const [logProviderFilter, setLogProviderFilter] = useState('ALL');
  const [refreshingLogs, setRefreshingLogs] = useState(false);

  // State Rekonsiliasi BRIVA Get Report
  const [reportForm, setReportForm] = useState({
    startDate: getDefaultYesterday(),
    startTime: '00:00:00+07:00',
    endTime: '23:59:59+07:00',
    customerCode: '',
    uniqueCode: '',
  });
  const [reportLoading, setReportLoading] = useState(false);
  const [reportResult, setReportResult] = useState(null);
  const [reportError, setReportError] = useState('');

  // State Manajemen BRIVA WS
  const [manageForm, setManageForm] = useState({
    no_registrasi: '',
    action: 'status',
    paidStatus: 'Y',
  });
  const [manageLoading, setManageLoading] = useState(false);
  const [manageResult, setManageResult] = useState(null);
  const [manageError, setManageError] = useState('');

  // State Simulator Sandbox
  const [simForm, setSimForm] = useState({
    no_registrasi: '',
    metode: 'BRIVA',
    amount: '',
  });
  const [simLoading, setSimLoading] = useState(false);
  const [simResult, setSimResult] = useState(null);
  const [simError, setSimError] = useState('');

  const fetchAll = useCallback(async () => {
    setRefreshingLogs(true);
    try {
      const [statusRes, logsRes] = await Promise.all([
        axiosInstance.get('/payment/admin/status/'),
        axiosInstance.get('/payment/admin/logs/'),
      ]);
      setConfigStatus(statusRes.data);
      setLogs(Array.isArray(logsRes.data) ? logsRes.data : logsRes.data?.results || []);
    } catch (err) {
      console.error('Gagal memuat data monitoring BRI:', err);
    } finally {
      setLoadingInit(false);
      setRefreshingLogs(false);
    }
  }, []);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  const handleFetchReport = async (e) => {
    e.preventDefault();
    setReportLoading(true);
    setReportError('');
    setReportResult(null);
    try {
      const payload = {
        startDate: reportForm.startDate,
        startTime: reportForm.startTime,
        endTime: reportForm.endTime,
      };
      if (reportForm.customerCode.trim()) payload.customerCode = reportForm.customerCode.trim();
      if (reportForm.uniqueCode.trim()) payload.uniqueCode = reportForm.uniqueCode.trim();

      const res = await axiosInstance.post('/payment/admin/briva/report/', payload);
      setReportResult(res.data);
    } catch (err) {
      setReportError(err.response?.data?.message || err.response?.data?.error || 'Gagal mengambil laporan Get Report BRIVA.');
    } finally {
      setReportLoading(false);
    }
  };

  const handleManageBriva = async (e) => {
    e.preventDefault();
    if (!manageForm.no_registrasi.trim()) {
      setManageError('Nomor registrasi wajib diisi.');
      return;
    }
    setManageLoading(true);
    setManageError('');
    setManageResult(null);
    try {
      const payload = {
        no_registrasi: manageForm.no_registrasi.trim().toUpperCase(),
        action: manageForm.action,
      };
      if (manageForm.action === 'update_status') {
        payload.paidStatus = manageForm.paidStatus;
      }
      const res = await axiosInstance.post('/payment/admin/briva/manage/', payload);
      setManageResult(res.data);
      await fetchAll();
    } catch (err) {
      setManageError(err.response?.data?.message || err.response?.data?.error || 'Operasi BRIVA WS gagal.');
    } finally {
      setManageLoading(false);
    }
  };

  const handleSimulateCallback = async (e) => {
    e.preventDefault();
    if (!simForm.no_registrasi.trim()) {
      setSimError('Nomor registrasi wajib diisi.');
      return;
    }
    setSimLoading(true);
    setSimError('');
    setSimResult(null);
    try {
      const payload = {
        no_registrasi: simForm.no_registrasi.trim().toUpperCase(),
        metode: simForm.metode,
      };
      if (simForm.amount.trim()) payload.amount = simForm.amount.trim();

      const res = await axiosInstance.post('/payment/admin/sandbox/simulate-callback/', payload);
      setSimResult(res.data);
      await fetchAll();
    } catch (err) {
      setSimError(
        err.response?.data?.callback_response?.responseMessage ||
          err.response?.data?.error ||
          'Simulasi Push Notification gagal.'
      );
    } finally {
      setSimLoading(false);
    }
  };

  const filteredLogs = logs.filter((item) => {
    if (logProviderFilter !== 'ALL' && item.provider !== logProviderFilter) return false;
    if (!logSearch.trim()) return true;
    const q = logSearch.trim().toLowerCase();
    return (
      String(item.no_registrasi || '').toLowerCase().includes(q) ||
      String(item.action || '').toLowerCase().includes(q) ||
      String(item.external_id || '').toLowerCase().includes(q) ||
      String(item.partner_reference_no || '').toLowerCase().includes(q) ||
      String(item.bri_reference_no || '').toLowerCase().includes(q) ||
      String(item.response_code || '').toLowerCase().includes(q)
    );
  });

  if (loadingInit) {
    return (
      <div className="p-16 text-center text-slate-500 flex flex-col items-center gap-3">
        <FaSpinner className="animate-spin text-3xl text-secondary" />
        <span className="text-sm font-semibold">Memuat konsol BRIAPI SNAP & Rekonsiliasi...</span>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-gradient-to-r from-primary via-emerald-800 to-emerald-950 text-white rounded-3xl p-6 sm:p-7 shadow-lg flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <span className="text-xs font-extrabold uppercase tracking-widest text-emerald-300 bg-white/10 px-3 py-1 rounded-full inline-block mb-2">
            BRIAPI SNAP BI MONITORING & REKONSILIASI
          </span>
          <h1 className="text-2xl sm:text-3xl font-black tracking-tight">
            Konsol BRI SNAP, Audit Log, & Rekon H+1
          </h1>
          <p className="text-xs sm:text-sm text-emerald-100/90 mt-1 max-w-2xl">
            Pantau kesiapan kredensial SNAP, audit log transaksi API/Webhook, kelola Virtual Account BRIVA, dan tarik laporan rekonsiliasi harian.
          </p>
        </div>
        <button
          type="button"
          onClick={fetchAll}
          disabled={refreshingLogs}
          className="inline-flex items-center gap-2 bg-white/15 hover:bg-white/25 text-white font-bold text-xs px-4 py-2.5 rounded-xl border border-white/20 cursor-pointer disabled:opacity-50 self-start sm:self-center"
        >
          <FaSyncAlt className={refreshingLogs ? 'animate-spin' : ''} />
          <span>Refresh Data</span>
        </button>
      </div>

      {/* Ringkasan Kesiapan Sistem BRI */}
      {configStatus && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-1">
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Environment Aktif</p>
            <div className="flex items-center gap-2">
              <span
                className={`text-xs font-black px-2.5 py-1 rounded-full ${
                  configStatus.is_production
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-blue-100 text-blue-800'
                }`}
              >
                {configStatus.is_production ? 'PRODUCTION' : 'SANDBOX'}
              </span>
            </div>
            <p className="text-[11px] font-mono text-slate-500 truncate">{configStatus.base_url}</p>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-1.5">
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Kunci & Kredensial</p>
            <div className="flex flex-wrap gap-1.5 text-[11px] font-bold">
              <span className={`px-2 py-0.5 rounded ${configStatus.has_client_id ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-700'}`}>
                Client ID {configStatus.has_client_id ? '✓' : '✕'}
              </span>
              <span className={`px-2 py-0.5 rounded ${configStatus.has_client_secret ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-700'}`}>
                Secret {configStatus.has_client_secret ? '✓' : '✕'}
              </span>
              <span className={`px-2 py-0.5 rounded ${configStatus.has_private_key ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-700'}`}>
                RSA Key {configStatus.has_private_key ? '✓' : '✕'}
              </span>
            </div>
            <p className="text-[11px] font-mono text-slate-500 truncate">
              Inst: {configStatus.briva_institution_code || '-'} | MID: {configStatus.merchant_id || '-'}
            </p>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-1.5">
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Keamanan Webhook Inbound</p>
            <div className="flex flex-wrap gap-1.5 text-[11px] font-bold">
              <span className={`px-2 py-0.5 rounded ${configStatus.webhook_verify_signature ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}`}>
                Signature: {configStatus.webhook_verify_signature ? 'AKTIF' : 'OFF (Sandbox)'}
              </span>
              <span className={`px-2 py-0.5 rounded ${configStatus.webhook_verify_timestamp ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}`}>
                Timestamp: {configStatus.webhook_verify_timestamp ? 'AKTIF' : 'OFF'}
              </span>
            </div>
            <p className="text-[11px] text-slate-500">
              Bank PubKey: {configStatus.has_bank_public_key ? 'Terpasang' : 'Belum diisi'}
            </p>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-1.5">
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Proteksi Admin (2FA MFA)</p>
            <div className="flex items-center gap-2 text-xs font-bold">
              <FaKey className={configStatus.admin_totp_enabled ? 'text-emerald-600' : 'text-amber-600'} />
              <span className={configStatus.admin_totp_enabled ? 'text-emerald-800' : 'text-amber-800'}>
                {configStatus.admin_totp_enabled ? 'TOTP 2FA Aktif' : 'Password + JWT (TOTP Opsional)'}
              </span>
            </div>
            <p className="text-[11px] text-slate-500">
              Simulator Sandbox: {configStatus.sandbox_simulator_allowed ? 'Aktif (DEBUG)' : 'Terkunci'}
            </p>
          </div>
        </div>
      )}

      {/* Tab Switcher */}
      <div className="bg-white rounded-2xl border border-slate-200 p-2 flex flex-wrap gap-2 shadow-xs">
        <button
          type="button"
          onClick={() => setActiveTab('logs')}
          className={`px-4 py-2.5 rounded-xl text-xs font-bold flex items-center gap-2 cursor-pointer transition-all ${
            activeTab === 'logs' ? 'bg-primary text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <FaReceipt />
          <span>Audit Log Transaksi ({logs.length})</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('report')}
          className={`px-4 py-2.5 rounded-xl text-xs font-bold flex items-center gap-2 cursor-pointer transition-all ${
            activeTab === 'report' ? 'bg-primary text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <FaClock />
          <span>Rekonsiliasi H+1 (Get Report BRIVA)</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('manage')}
          className={`px-4 py-2.5 rounded-xl text-xs font-bold flex items-center gap-2 cursor-pointer transition-all ${
            activeTab === 'manage' ? 'bg-primary text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          <FaUniversity />
          <span>Manajemen BRIVA WS</span>
        </button>
        {configStatus?.sandbox_simulator_allowed && (
          <button
            type="button"
            onClick={() => setActiveTab('sandbox')}
            className={`px-4 py-2.5 rounded-xl text-xs font-bold flex items-center gap-2 cursor-pointer transition-all ${
              activeTab === 'sandbox' ? 'bg-amber-600 text-white shadow-xs' : 'text-amber-700 hover:bg-amber-50'
            }`}
          >
            <FaQrcode />
            <span>Simulator Push Notif (Sandbox)</span>
          </button>
        )}
      </div>

      {/* TAB 1: AUDIT LOG */}
      {activeTab === 'logs' && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4 shadow-xs">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-black text-slate-900">Riwayat Komunikasi API & Webhook BRI SNAP</h2>
              <p className="text-xs text-slate-500">Menampilkan hingga 200 catatan terakhir dari tabel PaymentTransactionLog (tanpa secret/token).</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={logProviderFilter}
                onChange={(e) => setLogProviderFilter(e.target.value)}
                className="bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-semibold text-slate-700 outline-none"
              >
                <option value="ALL">Semua Provider</option>
                <option value="BRI_SNAP">Token B2B</option>
                <option value="BRI_SNAP_QRIS">QRIS MPM v1.1</option>
                <option value="BRI_SNAP_BRIVA">BRIVA WS</option>
              </select>
              <div className="relative">
                <FaSearch className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-xs" />
                <input
                  type="text"
                  value={logSearch}
                  onChange={(e) => setLogSearch(e.target.value)}
                  placeholder="Cari No. Reg / Ref / Code..."
                  className="pl-8 pr-3 py-2 bg-slate-50 border border-slate-300 rounded-xl text-xs outline-none focus:border-primary"
                />
              </div>
            </div>
          </div>

          <div className="overflow-x-auto border border-slate-200 rounded-xl">
            <table className="w-full text-left text-xs border-collapse min-w-max">
              <thead className="bg-slate-50 text-slate-600 uppercase font-extrabold border-b border-slate-200">
                <tr>
                  <th className="py-3 px-3">Waktu</th>
                  <th className="py-3 px-3">No. Registrasi</th>
                  <th className="py-3 px-3">Provider / Action</th>
                  <th className="py-3 px-3">HTTP / Code</th>
                  <th className="py-3 px-3">External / Partner Ref</th>
                  <th className="py-3 px-3">BRI Ref</th>
                  <th className="py-3 px-3">Status & Keterangan</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredLogs.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-8 text-center text-slate-400 font-semibold">
                      Belum ada catatan log transaksi yang cocok.
                    </td>
                  </tr>
                ) : (
                  filteredLogs.map((log) => (
                    <tr key={log.id} className="hover:bg-slate-50/70">
                      <td className="py-2.5 px-3 font-mono text-[11px] text-slate-500">
                        {log.created_at ? new Date(log.created_at).toLocaleString('id-ID') : '-'}
                      </td>
                      <td className="py-2.5 px-3 font-mono font-bold text-slate-800">{log.no_registrasi || '-'}</td>
                      <td className="py-2.5 px-3">
                        <span className="font-bold text-slate-800 block">{log.action}</span>
                        <span className="text-[10px] text-slate-500 font-mono">{log.provider}</span>
                      </td>
                      <td className="py-2.5 px-3 font-mono">
                        <span className="font-bold text-slate-800">{log.http_status || '-'}</span>
                        {log.response_code && (
                          <span className="block text-[10px] text-slate-500">{log.response_code}</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">
                        <div>Ext: {log.external_id || '-'}</div>
                        <div>Ref: {log.partner_reference_no || '-'}</div>
                      </td>
                      <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">
                        {log.bri_reference_no || '-'}
                      </td>
                      <td className="py-2.5 px-3 max-w-xs">
                        {log.is_success ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-bold text-[10px]">
                            <FaCheckCircle /> Sukses
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-100 text-rose-700 font-bold text-[10px]">
                            <FaTimesCircle /> Gagal
                          </span>
                        )}
                        {log.error_message && (
                          <p className="text-[11px] text-rose-700 mt-1 break-words">{log.error_message}</p>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 2: GET REPORT BRIVA H+1 */}
      {activeTab === 'report' && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 space-y-5 shadow-xs">
          <div>
            <h2 className="text-base font-black text-slate-900">Laporan Transaksi BRIVA (POST /snap/v1.0/transfer-va/report)</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Sesuai ketentuan BRIAPI, Get Report digunakan untuk rekonsiliasi minimal 24 jam (H+1) dengan rentang maksimal 24 jam.
            </p>
          </div>

          <form onSubmit={handleFetchReport} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Tanggal Transaksi</label>
              <input
                type="date"
                value={reportForm.startDate}
                onChange={(e) => setReportForm({ ...reportForm, startDate: e.target.value })}
                required
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-primary"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Start Time (WIB)</label>
              <input
                type="text"
                value={reportForm.startTime}
                onChange={(e) => setReportForm({ ...reportForm, startTime: e.target.value })}
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-primary"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">End Time (WIB)</label>
              <input
                type="text"
                value={reportForm.endTime}
                onChange={(e) => setReportForm({ ...reportForm, endTime: e.target.value })}
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-primary"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Customer Code (Opsional)</label>
              <input
                type="text"
                value={reportForm.customerCode}
                onChange={(e) => setReportForm({ ...reportForm, customerCode: e.target.value })}
                placeholder="13 digit customerNo"
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-primary"
              />
            </div>
            <button
              type="submit"
              disabled={reportLoading}
              className="bg-primary hover:bg-emerald-900 text-white font-bold text-xs px-4 py-2.5 rounded-xl cursor-pointer disabled:opacity-50"
            >
              {reportLoading ? 'Menarik Report BRI...' : 'Tarik Laporan BRIVA'}
            </button>
          </form>

          {reportError && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700 flex items-center gap-2">
              <FaExclamationTriangle />
              <span>{reportError}</span>
            </div>
          )}

          {reportResult && (
            <div className="space-y-3">
              <p className="text-xs font-bold text-emerald-800 bg-emerald-50 border border-emerald-200 px-3 py-2 rounded-xl">
                Ditemukan {reportResult.transactions?.length || 0} transaksi pada laporan BRIVA.
              </p>
              <div className="overflow-x-auto border border-slate-200 rounded-xl">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="bg-slate-50 text-slate-600 uppercase font-bold border-b border-slate-200">
                    <tr>
                      <th className="py-2.5 px-3">Virtual Account</th>
                      <th className="py-2.5 px-3">Nama Customer</th>
                      <th className="py-2.5 px-3">Trx ID</th>
                      <th className="py-2.5 px-3">Nominal</th>
                      <th className="py-2.5 px-3">Waktu Transaksi</th>
                      <th className="py-2.5 px-3">Channel / Keterangan</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(reportResult.transactions || []).length === 0 ? (
                      <tr>
                        <td colSpan={6} className="py-6 text-center text-slate-400">
                          Tidak ada transaksi pada rentang waktu yang dipilih.
                        </td>
                      </tr>
                    ) : (
                      reportResult.transactions.map((tx, i) => (
                        <tr key={i}>
                          <td className="py-2.5 px-3 font-mono font-bold">{(tx.virtualAccountNo || '').trim()}</td>
                          <td className="py-2.5 px-3">{tx.virtualAccountName || '-'}</td>
                          <td className="py-2.5 px-3 font-mono">{tx.trxId || '-'}</td>
                          <td className="py-2.5 px-3 font-mono font-bold">
                            Rp {Number(tx.totalAmount?.value || 0).toLocaleString('id-ID')}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px]">{tx.trxDateTime || '-'}</td>
                          <td className="py-2.5 px-3 text-[11px]">
                            {tx.additionalInfo?.channel || '-'} — {tx.additionalInfo?.description || '-'}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: MANAJEMEN BRIVA WS */}
      {activeTab === 'manage' && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 space-y-5 shadow-xs">
          <div>
            <h2 className="text-base font-black text-slate-900">Manajemen Virtual Account BRIVA WS (SNAP BI)</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Eksekusi operasi Check Status, Inquiry Detail, Update VA, Update Status Bayar, atau Hapus VA berdasarkan Nomor Registrasi siswa.
            </p>
          </div>

          <form onSubmit={handleManageBriva} className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Nomor Registrasi</label>
              <input
                type="text"
                value={manageForm.no_registrasi}
                onChange={(e) => setManageForm({ ...manageForm, no_registrasi: e.target.value })}
                placeholder="MIS-2026-xxxxxx"
                required
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-primary"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Aksi BRIVA WS</label>
              <select
                value={manageForm.action}
                onChange={(e) => setManageForm({ ...manageForm, action: e.target.value })}
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-semibold outline-none focus:border-primary"
              >
                <option value="status">Inquiry Status (/transfer-va/status)</option>
                <option value="inquiry">Inquiry Detail (/transfer-va/inquiry-va)</option>
                <option value="update">Update VA (/transfer-va/update-va)</option>
                <option value="update_status">Update Status (/transfer-va/update-status)</option>
                <option value="delete">Delete VA (/transfer-va/delete-va)</option>
              </select>
            </div>
            {manageForm.action === 'update_status' && (
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">paidStatus</label>
                <select
                  value={manageForm.paidStatus}
                  onChange={(e) => setManageForm({ ...manageForm, paidStatus: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-semibold outline-none focus:border-primary"
                >
                  <option value="Y">Y (Paid)</option>
                  <option value="N">N (Not Paid)</option>
                </select>
              </div>
            )}
            <button
              type="submit"
              disabled={manageLoading}
              className="bg-primary hover:bg-emerald-900 text-white font-bold text-xs px-4 py-2.5 rounded-xl cursor-pointer disabled:opacity-50"
            >
              {manageLoading ? 'Memproses ke BRI...' : 'Eksekusi Aksi BRI'}
            </button>
          </form>

          {manageError && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700">
              {manageError}
            </div>
          )}

          {manageResult && (
            <pre className="p-4 rounded-xl bg-slate-900 text-emerald-300 text-xs font-mono overflow-x-auto">
              {JSON.stringify(manageResult, null, 2)}
            </pre>
          )}
        </div>
      )}

      {/* TAB 4: SIMULATOR SANDBOX */}
      {activeTab === 'sandbox' && configStatus?.sandbox_simulator_allowed && (
        <div className="bg-white rounded-2xl border border-amber-300 p-5 sm:p-6 space-y-5 shadow-xs">
          <div className="flex items-start gap-3">
            <FaShieldAlt className="text-amber-600 text-xl shrink-0 mt-0.5" />
            <div>
              <h2 className="text-base font-black text-slate-900">Simulator Push Notification (Khusus Sandbox & DEBUG=True)</h2>
              <p className="text-xs text-slate-600 mt-0.5">
                Menguji alur callback pelunasan tagihan BRIVA atau QRIS secara end-to-end. Fitur ini otomatis terkunci (`403 Forbidden`) di mode Production.
              </p>
            </div>
          </div>

          <form onSubmit={handleSimulateCallback} className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Nomor Registrasi</label>
              <input
                type="text"
                value={simForm.no_registrasi}
                onChange={(e) => setSimForm({ ...simForm, no_registrasi: e.target.value })}
                placeholder="MIS-2026-xxxxxx"
                required
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-amber-600"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Kanal Pembayaran</label>
              <select
                value={simForm.metode}
                onChange={(e) => setSimForm({ ...simForm, metode: e.target.value })}
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-semibold outline-none focus:border-amber-600"
              >
                <option value="BRIVA">BRIVA Push Notification</option>
                <option value="QRIS">QRIS MPM Notif</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Nominal Bayar (Opsional)</label>
              <input
                type="number"
                value={simForm.amount}
                onChange={(e) => setSimForm({ ...simForm, amount: e.target.value })}
                placeholder="Kosong = sesuai tagihan"
                className="w-full bg-slate-50 border border-slate-300 rounded-xl px-3 py-2 text-xs font-mono outline-none focus:border-amber-600"
              />
            </div>
            <button
              type="submit"
              disabled={simLoading}
              className="bg-amber-600 hover:bg-amber-700 text-white font-bold text-xs px-4 py-2.5 rounded-xl cursor-pointer disabled:opacity-50"
            >
              {simLoading ? 'Mengirim Simulasi...' : 'Kirim Simulasi Callback'}
            </button>
          </form>

          {simError && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700">
              {simError}
            </div>
          )}

          {simResult && (
            <pre className="p-4 rounded-xl bg-slate-900 text-emerald-300 text-xs font-mono overflow-x-auto">
              {JSON.stringify(simResult, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
