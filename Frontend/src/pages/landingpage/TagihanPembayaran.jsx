import axiosInstance, { getBackendOrigin } from '../../api/axiosInstance';
import { useState, useEffect, useCallback } from 'react';
import { useParams, useLocation, useSearchParams, Link } from 'react-router-dom';
import { QRCodeSVG } from 'qrcode.react';
import {
  FaBuilding,
  FaCheckCircle,
  FaClock,
  FaArrowLeft,
  FaExclamationTriangle,
  FaCheck,
  FaTag,
  FaFileInvoiceDollar,
  FaQrcode,
  FaArrowRight,
  FaFileUpload,
  FaExternalLinkAlt,
  FaSpinner,
  FaSyncAlt,
  FaUniversity,
  FaCopy,
  FaLock,
} from 'react-icons/fa';

const unitConfig = {
  tpa: { name: 'TPA Mentari Islamic School', tag: 'TPA MENTARI ISLAMIC SCHOOL KLATEN' },
  kb: { name: 'KB Mentari Islamic School', tag: 'KB MENTARI ISLAMIC SCHOOL KLATEN' },
  tk: { name: 'TK Mentari Islamic School', tag: 'TK MENTARI ISLAMIC SCHOOL KLATEN' },
  sd: { name: 'SD Mentari Islamic School', tag: 'SD MENTARI ISLAMIC SCHOOL KLATEN' },
  smp: { name: 'SMP Mentari Islamic School', tag: 'SMP MENTARI ISLAMIC SCHOOL KLATEN' },
  sma: { name: 'SMA Mentari Islamic School', tag: 'SMA MENTARI ISLAMIC SCHOOL KLATEN' },
};

export default function TagihanPembayaran() {
  const { id } = useParams();
  const location = useLocation();
  const [searchParams] = useSearchParams();

  const isIdRegNo = id && id.toUpperCase().startsWith('MIS');
  const candidateId = (location.state?.regNo || (isIdRegNo ? id.toUpperCase() : '')).trim();

  const queryToken = searchParams.get('token') || '';
  const stateToken = location.state?.invoiceToken || '';
  const storedToken = candidateId ? sessionStorage.getItem(`invoice_token_${candidateId}`) || '' : '';
  const invoiceToken = queryToken || stateToken || storedToken;

  useEffect(() => {
    if (queryToken && candidateId) {
      sessionStorage.setItem(`invoice_token_${candidateId}`, queryToken);
    }
  }, [queryToken, candidateId]);

  const [tagihanApi, setTagihanApi] = useState(null);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [accessDeniedMsg, setAccessDeniedMsg] = useState('');

  const [activeMethod, setActiveMethod] = useState('QRIS'); // 'QRIS' | 'BRIVA'
  const [isGeneratingPay, setIsGeneratingPay] = useState(false);
  const [paymentActionMsg, setPaymentActionMsg] = useState('');
  const [isChecking, setIsChecking] = useState(false);
  const [checkMsg, setCheckMsg] = useState('');

  const [isUploadingBukti, setIsUploadingBukti] = useState(false);
  const [buktiSuccessMsg, setBuktiSuccessMsg] = useState('');

  const [voucherInput, setVoucherInput] = useState('');
  const [voucherLoading, setVoucherLoading] = useState(false);
  const [voucherError, setVoucherError] = useState('');
  const [copiedVa, setCopiedVa] = useState(false);

  const getTokenHeaders = useCallback(() => {
    const h = {};
    if (invoiceToken) h['X-Invoice-Token'] = invoiceToken;
    return h;
  }, [invoiceToken]);

  const fetchTagihan = useCallback(async () => {
    if (!candidateId) {
      setAccessDeniedMsg('Nomor registrasi tagihan tidak ditemukan di URL.');
      setLoadingInitial(false);
      return;
    }
    try {
      const res = await axiosInstance.get(`/payment/tagihan/${encodeURIComponent(candidateId)}/`, {
        headers: getTokenHeaders(),
      });
      setTagihanApi(res.data);
      setAccessDeniedMsg('');
      if (res.data?.metode_pembayaran === 'BRIVA' && res.data?.briva_no && !res.data?.qris_string) {
        setActiveMethod('BRIVA');
      }
    } catch (err) {
      const st = err.response?.status;
      if (st === 403) {
        setAccessDeniedMsg(
          'Halaman tagihan ini dilindungi demi privasi data calon santri. Silakan login terlebih dahulu ke Portal Calon Siswa untuk melihat invoice Anda.'
        );
      } else if (st === 404) {
        setAccessDeniedMsg(`Tagihan untuk nomor registrasi ${candidateId} tidak ditemukan.`);
      } else {
        setTagihanApi((prev) => {
          if (!prev) {
            setAccessDeniedMsg(
              err.response?.data?.error ||
                'Gagal memuat data tagihan dari server backend. Periksa koneksi API atau konfigurasi CORS server.'
            );
          }
          return prev;
        });
      }
    } finally {
      setLoadingInitial(false);
    }
  }, [candidateId, getTokenHeaders]);

  // Initial fetch + auto-polling setiap 5 detik selama tagihan belum LUNAS
  useEffect(() => {
    fetchTagihan();
    const intervalId = setInterval(() => {
      setTagihanApi((current) => {
        if (current && (current.status === 'PAID' || current.status === 'LUNAS')) {
          return current;
        }
        fetchTagihan();
        return current;
      });
    }, 5000);

    return () => clearInterval(intervalId);
  }, [fetchTagihan]);

  const handleUploadBukti = async (file) => {
    if (!file || !candidateId) return;
    if (file.size > 2 * 1024 * 1024) {
      alert('Ukuran file melebihi batas maksimal 2 MB.');
      return;
    }

    const formData = new FormData();
    formData.append('bukti_pembayaran', file);

    setIsUploadingBukti(true);
    setBuktiSuccessMsg('');
    try {
      const res = await axiosInstance.post(
        `/payment/upload-bukti/${encodeURIComponent(candidateId)}/`,
        formData,
        {
          headers: {
            ...getTokenHeaders(),
            'Content-Type': 'multipart/form-data',
          },
        }
      );
      setTagihanApi((prev) => ({
        ...(prev || {}),
        bukti_pembayaran: res.data.bukti_pembayaran,
      }));
      setBuktiSuccessMsg('Bukti pembayaran berhasil diunggah!');
    } catch (err) {
      alert(err.response?.data?.error || 'Gagal mengunggah bukti pembayaran.');
    } finally {
      setIsUploadingBukti(false);
    }
  };

  const handleRegeneratePayment = async (metode) => {
    if (!candidateId) return;
    setIsGeneratingPay(true);
    setPaymentActionMsg('');
    try {
      const res = await axiosInstance.post(
        `/payment/regenerate/${encodeURIComponent(candidateId)}/`,
        { metode },
        { headers: getTokenHeaders() }
      );
      if (res.data?.tagihan) {
        setTagihanApi(res.data.tagihan);
      }
      setPaymentActionMsg(res.data?.message || `Kode ${metode} berhasil dibuat.`);
    } catch (err) {
      if (err.response?.data?.tagihan) {
        setTagihanApi(err.response.data.tagihan);
      }
      setPaymentActionMsg(
        err.response?.data?.error || `Gagal membuat kode ${metode} dari BRI SNAP.`
      );
    } finally {
      setIsGeneratingPay(false);
    }
  };

  const handleCekPembayaran = async () => {
    if (!candidateId) return;
    setIsChecking(true);
    setCheckMsg('');
    try {
      const res = await axiosInstance.post(
        `/payment/cek-pembayaran/${encodeURIComponent(candidateId)}/`,
        { metode: activeMethod },
        { headers: getTokenHeaders() }
      );
      if (res.data?.status === 'PAID') {
        setTagihanApi((prev) => ({ ...(prev || {}), status: 'PAID' }));
      }
      setCheckMsg(res.data?.message || 'Status pembayaran telah diperbarui.');
    } catch (err) {
      setCheckMsg(err.response?.data?.message || 'Gagal memeriksa status ke server BRI.');
    } finally {
      setIsChecking(false);
    }
  };

  const handleApplyVoucher = async (e) => {
    e.preventDefault();
    setVoucherError('');
    const code = voucherInput.trim().toUpperCase();
    if (!code) {
      setVoucherError('Silakan masukkan kode voucher.');
      return;
    }

    setVoucherLoading(true);
    try {
      const res = await axiosInstance.post(
        `/payment/apply-voucher/${encodeURIComponent(candidateId)}/`,
        { action: 'apply', kode_voucher: code },
        { headers: getTokenHeaders() }
      );
      if (res.data?.tagihan) {
        setTagihanApi(res.data.tagihan);
      }
      setVoucherInput('');
    } catch (err) {
      setVoucherError(err.response?.data?.error || 'Kode voucher tidak valid.');
    } finally {
      setVoucherLoading(false);
    }
  };

  const handleRemoveVoucher = async () => {
    setVoucherError('');
    setVoucherLoading(true);
    try {
      const res = await axiosInstance.post(
        `/payment/apply-voucher/${encodeURIComponent(candidateId)}/`,
        { action: 'remove' },
        { headers: getTokenHeaders() }
      );
      if (res.data?.tagihan) {
        setTagihanApi(res.data.tagihan);
      }
    } catch (err) {
      setVoucherError(err.response?.data?.error || 'Gagal menghapus voucher.');
    } finally {
      setVoucherLoading(false);
    }
  };

  const formatRupiah = (number) =>
    new Intl.NumberFormat('id-ID', {
      style: 'currency',
      currency: 'IDR',
      minimumFractionDigits: 0,
    }).format(number || 0);

  if (loadingInitial) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center bg-slate-100 gap-3 text-slate-600">
        <FaSpinner className="animate-spin text-3xl text-primary" />
        <p className="text-sm font-semibold">Memuat data tagihan resmi PPDB...</p>
      </div>
    );
  }

  if (accessDeniedMsg) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-100 p-4">
        <div className="max-w-md w-full bg-white rounded-3xl shadow-xl border border-slate-200 p-8 text-center space-y-5">
          <div className="w-16 h-16 rounded-2xl bg-amber-100 text-amber-700 mx-auto flex items-center justify-center text-2xl">
            <FaLock />
          </div>
          <div className="space-y-2">
            <h2 className="text-xl font-black text-slate-900">Akses Invoice Terlindungi</h2>
            <p className="text-xs sm:text-sm text-slate-600 leading-relaxed">{accessDeniedMsg}</p>
          </div>
          <div className="flex flex-col gap-2.5">
            <Link
              to="/login"
              className="w-full py-3 rounded-xl bg-primary hover:bg-emerald-900 text-white font-bold text-sm transition-all"
            >
              Login ke Portal Calon Siswa
            </Link>
            <Link
              to="/"
              className="w-full py-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs transition-all"
            >
              ← Kembali ke Beranda
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const unitFromApi = tagihanApi?.pendaftar_unit?.toLowerCase();
  const currentUnitKey = unitFromApi || (location.state?.unitId || 'sd').toLowerCase();
  const currentUnit = unitConfig[currentUnitKey] || unitConfig.sd;

  const candidateName = tagihanApi?.pendaftar_nama || location.state?.nama || '-';
  const kodeUnik = tagihanApi?.kode_unik ?? 0;
  const biayaPokok = tagihanApi?.biaya_pokok ?? 0;
  const potonganVoucher = tagihanApi?.potongan_voucher ?? 0;
  const totalTagihan = tagihanApi?.total_tagihan ?? Math.max(0, biayaPokok - potonganVoucher + kodeUnik);
  const isPaid = tagihanApi?.status === 'PAID' || tagihanApi?.status === 'LUNAS';
  const isProductionBri = Boolean(tagihanApi?.is_production);

  return (
    <div
      className="min-h-screen py-10 sm:py-16 px-4 sm:px-6 lg:px-8 flex items-center justify-center relative bg-slate-100 font-sans"
      style={{
        backgroundImage: 'radial-gradient(#cbd5e1 1.2px, transparent 1.2px)',
        backgroundSize: '22px 22px',
      }}
    >
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-6xl h-96 bg-emerald-200/30 blur-3xl rounded-full pointer-events-none -z-0"></div>

      <div className="bg-white rounded-3xl shadow-2xl shadow-emerald-950/15 border border-emerald-100/90 overflow-hidden flex flex-col lg:flex-row w-full max-w-5xl xl:max-w-6xl relative z-10 transition-all">
        {/* PANEL KIRI */}
        <div className="lg:w-[35%] bg-gradient-to-br from-emerald-950 via-primary to-emerald-800 text-white p-8 sm:p-10 flex flex-col justify-between relative overflow-hidden shrink-0">
          <div className="absolute top-0 right-0 w-56 h-56 bg-white/5 rounded-full blur-2xl pointer-events-none -mr-16 -mt-16"></div>
          <div className="absolute bottom-0 left-0 w-56 h-56 bg-emerald-400/10 rounded-full blur-2xl pointer-events-none -ml-16 -mb-16"></div>

          <div className="relative z-10 space-y-8">
            <div className="flex items-center gap-3.5">
              <div className="w-12 h-12 bg-white/10 backdrop-blur-xs rounded-2xl border border-white/20 flex items-center justify-center shadow-inner shrink-0">
                <FaBuilding className="text-secondary text-2xl" />
              </div>
              <div>
                <h2 className="text-xs font-black uppercase tracking-wider text-emerald-300 leading-tight">
                  PKBM MENTARI KAYAARTA
                </h2>
                <p className="text-xs font-semibold text-emerald-100 mt-0.5">
                  Mentari Islamic School Klaten
                </p>
              </div>
            </div>

            <div className="space-y-3">
              <div className="inline-block px-3 py-1 rounded-full text-[11px] font-bold bg-white/10 text-emerald-200 border border-white/15">
                BRI SNAP Open API
              </div>
              <h1 className="text-2xl sm:text-3xl font-black text-white leading-snug tracking-tight">
                Pembayaran Pendaftaran Resmi
              </h1>
              <p className="text-sm text-emerald-100/90 leading-relaxed font-normal">
                Sistem pembayaran terintegrasi Bank Rakyat Indonesia (QRIS Dinamis & BRIVA) dengan verifikasi otomatis real-time.
              </p>
            </div>

            <ul className="space-y-4 pt-2">
              <li className="flex items-center gap-3.5">
                <div className="w-7 h-7 rounded-full bg-emerald-500/25 border border-emerald-400/30 flex items-center justify-center shrink-0">
                  <FaCheckCircle className="text-secondary text-sm" />
                </div>
                <span className="text-sm font-semibold text-emerald-50">
                  QRIS MPM & Virtual Account BRIVA
                </span>
              </li>
              <li className="flex items-center gap-3.5">
                <div className="w-7 h-7 rounded-full bg-emerald-500/25 border border-emerald-400/30 flex items-center justify-center shrink-0">
                  <FaCheckCircle className="text-secondary text-sm" />
                </div>
                <span className="text-sm font-semibold text-emerald-50">
                  Tanda Tangan Digital RSA-SHA256 & HMAC
                </span>
              </li>
              <li className="flex items-center gap-3.5">
                <div className="w-7 h-7 rounded-full bg-emerald-500/25 border border-emerald-400/30 flex items-center justify-center shrink-0">
                  <FaCheckCircle className="text-secondary text-sm" />
                </div>
                <span className="text-sm font-semibold text-emerald-50">
                  Rekonsiliasi & Webhook Real-Time
                </span>
              </li>
            </ul>
          </div>

          <div className="pt-8 relative z-10 border-t border-emerald-800/60 mt-8">
            <Link
              to="/"
              className="inline-flex items-center gap-2.5 text-xs sm:text-sm font-bold text-emerald-200 hover:text-white transition-colors group"
            >
              <FaArrowLeft className="text-xs group-hover:-translate-x-1 transition-transform" />
              <span>Kembali ke Halaman Utama</span>
            </Link>
          </div>
        </div>

        {/* PANEL KANAN */}
        <div className="lg:w-[65%] bg-white p-7 sm:p-10 lg:p-12 flex flex-col justify-between space-y-7">
          <div className="space-y-6">
            <div className="border-b border-gray-100 pb-5">
              <div className="flex items-center gap-2 text-primary font-bold text-xs uppercase tracking-wider mb-1">
                <FaFileInvoiceDollar className="text-secondary text-sm" />
                <span>Invoice Pembayaran Pendaftaran</span>
              </div>
              <h2 className="text-2xl sm:text-3xl font-black text-gray-900 tracking-tight">
                Tagihan Pendaftaran
              </h2>
              <p className="text-xs sm:text-sm text-gray-500 mt-1">
                Status dan instruksi pembayaran resmi PPDB Mentari Islamic School
              </p>
            </div>

            {/* Detail Calon Siswa */}
            <div className="bg-slate-50/90 border border-slate-200/90 rounded-2xl p-5 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="space-y-1">
                <span className="text-xs font-black uppercase tracking-wider text-indigo-700 bg-indigo-50 px-2.5 py-1 rounded-md inline-block">
                  {currentUnit.tag}
                </span>
                <h3 className="text-lg sm:text-xl font-black text-gray-900 leading-snug">
                  {candidateName}
                </h3>
                <p className="text-xs font-mono font-medium text-gray-500">
                  Nomor Registrasi: <span className="font-bold text-gray-700">{candidateId}</span>
                </p>
              </div>

              <div className="shrink-0">
                {isPaid ? (
                  <span className="inline-flex items-center gap-2 px-4 py-2 rounded-full text-xs font-black bg-emerald-100 text-emerald-800 border border-emerald-300 shadow-2xs uppercase tracking-wider">
                    <FaCheck className="text-xs text-emerald-600" />
                    LUNAS
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-2 px-4 py-2 rounded-full text-xs font-bold bg-amber-100 text-amber-800 border border-amber-300 shadow-2xs">
                    <FaClock className="text-xs text-amber-600" />
                    Menunggu Pembayaran
                  </span>
                )}
              </div>
            </div>

            {/* Rincian Biaya */}
            <div className="bg-slate-50/70 border border-slate-200/80 rounded-2xl p-5 sm:p-6 space-y-4">
              <div className="flex items-center justify-between pb-2 border-b border-gray-200/70">
                <h4 className="text-xs font-black uppercase tracking-wider text-gray-500">
                  DETAIL BIAYA
                </h4>
                <span className="text-xs text-gray-500">Tahun Ajaran 2026/2027</span>
              </div>

              <div className="space-y-3 text-sm">
                <div className="flex justify-between items-center text-gray-700">
                  <span className="font-medium">Biaya Formulir & Pendaftaran</span>
                  <span className="font-bold text-gray-900">{formatRupiah(biayaPokok)}</span>
                </div>

                <div className="flex justify-between items-center text-gray-700">
                  <span className="text-gray-500 text-xs sm:text-sm">
                    Kode Unik <span className="text-xs text-gray-400">(verifikator rekonsiliasi)</span>
                  </span>
                  <span className="font-mono font-bold text-emerald-700">+ Rp {kodeUnik}</span>
                </div>

                {potonganVoucher > 0 && tagihanApi?.kode_voucher && (
                  <div className="flex justify-between items-center text-emerald-800 bg-emerald-50 px-3 py-2 rounded-xl border border-emerald-200 text-xs sm:text-sm font-semibold">
                    <span className="flex items-center gap-2">
                      <FaTag className="text-xs text-emerald-600" />
                      Diskon Voucher ({tagihanApi.kode_voucher})
                    </span>
                    <span className="font-mono font-bold">- {formatRupiah(potonganVoucher)}</span>
                  </div>
                )}

                <div className="pt-3 border-t border-gray-200 flex justify-between items-center">
                  <div>
                    <span className="font-extrabold text-gray-900 text-base sm:text-lg block">Total Tagihan</span>
                    <span className="text-xs text-gray-500">Nominal otomatis tertera pada QRIS / BRIVA</span>
                  </div>
                  <span className="font-black text-2xl sm:text-3xl text-indigo-700 font-mono tracking-tight">
                    {formatRupiah(totalTagihan)}
                  </span>
                </div>
              </div>
            </div>

            {/* Voucher Server-Verified */}
            {!isPaid && (
              <div className="bg-slate-50/70 border border-slate-200/80 rounded-2xl p-5 sm:p-6 space-y-3">
                <div>
                  <h4 className="font-bold text-gray-900 text-sm sm:text-base">
                    Punya Kode Voucher?
                  </h4>
                  <p className="text-xs text-gray-500 mt-0.5">
                    Masukkan kode voucher resmi dari panitia PPDB (divalidasi server dan otomatis memperbarui QRIS).
                  </p>
                </div>

                {tagihanApi?.kode_voucher ? (
                  <div className="flex items-center justify-between bg-white px-4 py-3 rounded-xl border border-emerald-300 shadow-2xs">
                    <span className="text-xs sm:text-sm font-bold text-emerald-800 flex items-center gap-2">
                      <FaCheck className="text-emerald-600" />
                      Voucher <span className="font-mono bg-emerald-100 px-2 py-0.5 rounded">{tagihanApi.kode_voucher}</span> aktif (-{formatRupiah(potonganVoucher)})
                    </span>
                    <button
                      type="button"
                      disabled={voucherLoading}
                      onClick={handleRemoveVoucher}
                      className="text-xs font-bold text-red-500 hover:text-red-700 underline cursor-pointer disabled:opacity-50"
                    >
                      Hapus Voucher
                    </button>
                  </div>
                ) : (
                  <form onSubmit={handleApplyVoucher} className="flex flex-col sm:flex-row gap-3">
                    <input
                      type="text"
                      value={voucherInput}
                      onChange={(e) => setVoucherInput(e.target.value)}
                      placeholder="MASUKKAN KODE VOUCHER"
                      className="flex-1 uppercase font-mono text-sm bg-white border border-gray-300 rounded-xl px-4 py-3 focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100 outline-none transition-all placeholder:text-gray-400"
                    />
                    <button
                      type="submit"
                      disabled={voucherLoading}
                      className="bg-indigo-600 hover:bg-indigo-700 active:bg-indigo-800 text-white font-bold px-7 py-3 rounded-xl text-sm transition-all cursor-pointer shadow-sm hover:shadow shrink-0 disabled:opacity-50"
                    >
                      {voucherLoading ? 'Memeriksa...' : 'Gunakan'}
                    </button>
                  </form>
                )}

                {voucherError && <p className="text-xs font-semibold text-red-600">{voucherError}</p>}
              </div>
            )}

            {/* Metode Pembayaran BRI SNAP: QRIS & BRIVA */}
            {!isPaid && (
              <div className="bg-slate-50/80 border border-slate-200/90 rounded-2xl p-5 sm:p-6 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="font-black text-indigo-700 text-xs uppercase tracking-wider flex items-center gap-2">
                    <FaQrcode className="text-sm" />
                    <span>Gateway Pembayaran BRI SNAP</span>
                  </h4>
                  <span
                    className={`text-[11px] font-bold px-2.5 py-0.5 rounded-full ${
                      isProductionBri
                        ? 'bg-emerald-100 text-emerald-800'
                        : 'bg-blue-100 text-blue-800'
                    }`}
                  >
                    {isProductionBri ? 'BRI SNAP Production' : 'BRI Sandbox Environment'}
                  </span>
                </div>

                {/* Switcher QRIS vs BRIVA */}
                <div className="grid grid-cols-2 gap-2 p-1 bg-slate-200/70 rounded-xl">
                  <button
                    type="button"
                    onClick={() => setActiveMethod('QRIS')}
                    className={`py-2.5 px-3 rounded-lg text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer ${
                      activeMethod === 'QRIS'
                        ? 'bg-white text-indigo-700 shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <FaQrcode />
                    <span>QRIS Dinamis</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveMethod('BRIVA')}
                    className={`py-2.5 px-3 rounded-lg text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer ${
                      activeMethod === 'BRIVA'
                        ? 'bg-white text-indigo-700 shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <FaUniversity />
                    <span>Virtual Account (BRIVA)</span>
                  </button>
                </div>

                {activeMethod === 'QRIS' ? (
                  <div className="text-center p-5 bg-white border border-slate-200 rounded-xl space-y-3">
                    {tagihanApi?.qris_string ? (
                      <>
                        <QRCodeSVG value={tagihanApi.qris_string} size={200} className="mx-auto" />
                        <p className="text-xs text-gray-600 font-medium">
                          Scan QRIS ini menggunakan BRImo, m-Banking Bank lain, GoPay, OVO, DANA, atau ShopeePay.
                        </p>
                        <button
                          type="button"
                          disabled={isGeneratingPay}
                          onClick={() => handleRegeneratePayment('QRIS')}
                          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-bold cursor-pointer disabled:opacity-50"
                        >
                          <FaSyncAlt className={isGeneratingPay ? 'animate-spin' : ''} />
                          <span>Buat Ulang QRIS</span>
                        </button>
                      </>
                    ) : (
                      <div className="flex flex-col items-center justify-center p-5 bg-amber-50 border border-amber-200 rounded-xl space-y-3">
                        <FaExclamationTriangle className="text-amber-500 text-3xl" />
                        <div className="space-y-1">
                          <p className="text-sm font-bold text-amber-950">QRIS Belum Tersedia</p>
                          <p className="text-xs text-amber-800 max-w-md">
                            Kode QRIS belum berhasil dimuat dari BRI SNAP atau perlu dibuat ulang setelah konfigurasi Sandbox/Production diaktifkan.
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={isGeneratingPay}
                          onClick={() => handleRegeneratePayment('QRIS')}
                          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                        >
                          <FaSyncAlt className={isGeneratingPay ? 'animate-spin' : ''} />
                          <span>{isGeneratingPay ? 'Membuat QRIS BRI...' : 'Generate QRIS BRI Sekarang'}</span>
                        </button>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="p-5 bg-white border border-slate-200 rounded-xl space-y-4">
                    {tagihanApi?.briva_no ? (
                      <div className="space-y-3 text-center">
                        <p className="text-xs font-bold text-slate-500 uppercase tracking-wider">
                          Nomor Virtual Account BRI (BRIVA)
                        </p>
                        <div className="inline-flex items-center gap-3 px-5 py-3 bg-indigo-50 border border-indigo-200 rounded-xl">
                          <span className="font-mono text-xl sm:text-2xl font-black text-indigo-800 tracking-wider">
                            {tagihanApi.briva_no}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard?.writeText(tagihanApi.briva_no);
                              setCopiedVa(true);
                              setTimeout(() => setCopiedVa(false), 2000);
                            }}
                            className="p-2 rounded-lg bg-white border border-indigo-200 text-indigo-700 hover:bg-indigo-100 cursor-pointer"
                            title="Salin Nomor BRIVA"
                          >
                            {copiedVa ? <FaCheck className="text-emerald-600" /> : <FaCopy />}
                          </button>
                        </div>
                        <p className="text-xs text-slate-600">
                          Transfer tepat sebesar <strong>{formatRupiah(totalTagihan)}</strong> melalui BRImo (Menu BRIVA) atau ATM BRI.
                        </p>
                        <button
                          type="button"
                          disabled={isGeneratingPay}
                          onClick={() => handleRegeneratePayment('BRIVA')}
                          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-bold cursor-pointer disabled:opacity-50"
                        >
                          <FaSyncAlt className={isGeneratingPay ? 'animate-spin' : ''} />
                          <span>Buat Ulang Nomor BRIVA</span>
                        </button>
                      </div>
                    ) : (
                      <div className="text-center space-y-3 p-4 bg-slate-50 rounded-xl border border-slate-200">
                        <p className="text-xs text-slate-600">
                          Klik tombol di bawah untuk membuat nomor Virtual Account BRI (BRIVA) khusus transaksi ini.
                        </p>
                        <button
                          type="button"
                          disabled={isGeneratingPay}
                          onClick={() => handleRegeneratePayment('BRIVA')}
                          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                        >
                          <FaUniversity />
                          <span>{isGeneratingPay ? 'Menghubungi BRI...' : 'Buat Nomor BRIVA'}</span>
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {paymentActionMsg && (
                  <p className="text-xs font-semibold text-slate-700 bg-white px-3 py-2 rounded-lg border border-slate-200">
                    {paymentActionMsg}
                  </p>
                )}
              </div>
            )}

            {/* Upload Bukti Pembayaran Manual */}
            <div className="bg-white border border-slate-200/90 rounded-2xl p-5 sm:p-6 space-y-3.5 shadow-xs">
              <div className="flex items-center justify-between">
                <h4 className="font-black text-slate-800 text-xs uppercase tracking-wider flex items-center gap-2">
                  <FaFileUpload className="text-secondary text-sm" />
                  <span>Upload Bukti Pembayaran (Manual / Cadangan)</span>
                </h4>
                <span className="text-[10px] font-bold px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200">
                  JPG / PNG / PDF (Maks 2MB)
                </span>
              </div>

              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
                <label
                  className={`flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl border-2 border-dashed ${
                    tagihanApi?.bukti_pembayaran
                      ? 'border-emerald-300 bg-emerald-50/50 text-emerald-800'
                      : 'border-slate-300 bg-slate-50/80 hover:bg-slate-100 text-slate-700'
                  } text-xs font-bold transition-all cursor-pointer ${
                    isUploadingBukti ? 'opacity-60 cursor-not-allowed' : ''
                  }`}
                >
                  {isUploadingBukti ? (
                    <>
                      <FaSpinner className="animate-spin text-secondary" />
                      <span>Mengunggah bukti pembayaran...</span>
                    </>
                  ) : tagihanApi?.bukti_pembayaran ? (
                    <>
                      <FaCheck className="text-emerald-600" />
                      <span>Bukti Terunggah (Klik untuk Ganti File)</span>
                    </>
                  ) : (
                    <>
                      <FaFileUpload className="text-secondary text-sm" />
                      <span>Pilih File Bukti Pembayaran (JPG/PNG/PDF)</span>
                    </>
                  )}
                  <input
                    type="file"
                    className="hidden"
                    accept=".jpg,.jpeg,.png,.pdf"
                    disabled={isUploadingBukti}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (file) handleUploadBukti(file);
                    }}
                  />
                </label>

                {tagihanApi?.bukti_pembayaran && (
                  <a
                    href={
                      tagihanApi.bukti_pembayaran.startsWith('http')
                        ? tagihanApi.bukti_pembayaran
                        : `${getBackendOrigin()}${tagihanApi.bukti_pembayaran}`
                    }
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center justify-center gap-1.5 px-4 py-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-bold border border-slate-300 transition-colors shrink-0"
                  >
                    <span>Lihat Struk</span>
                    <FaExternalLinkAlt className="text-[10px]" />
                  </a>
                )}
              </div>

              {buktiSuccessMsg && (
                <div className="text-xs font-bold text-emerald-800 bg-emerald-100/80 px-3 py-2 rounded-lg border border-emerald-300 flex items-center gap-2">
                  <FaCheck className="text-emerald-700 shrink-0" />
                  <span>{buktiSuccessMsg}</span>
                </div>
              )}
            </div>

            {/* Status Pembayaran + Tombol Cek Real BRI SNAP */}
            <div className="space-y-4">
              {isPaid ? (
                <div className="p-6 bg-emerald-50 border-2 border-emerald-300 rounded-2xl text-center space-y-3">
                  <div className="w-12 h-12 rounded-full bg-emerald-100 text-emerald-700 mx-auto flex items-center justify-center text-xl shadow-xs">
                    <FaCheck />
                  </div>
                  <div>
                    <span className="inline-block px-3.5 py-1 rounded-full text-xs font-black bg-emerald-200 text-emerald-950 uppercase tracking-wider mb-1.5">
                      Status: PEMBAYARAN LUNAS
                    </span>
                    <p className="text-base sm:text-lg font-black text-emerald-950">
                      Pembayaran Berhasil Diverifikasi!
                    </p>
                    <p className="text-xs text-emerald-800 mt-1">
                      Alhamdulillah, tagihan pendaftaran untuk Nomor Registrasi{' '}
                      <span className="font-mono font-bold">{candidateId}</span> telah tercatat LUNAS.
                    </p>
                  </div>
                  <div className="pt-2">
                    <Link
                      to="/login"
                      className="inline-flex items-center justify-center gap-2 px-7 py-3.5 rounded-xl bg-primary hover:bg-primary/90 text-white font-bold text-xs sm:text-sm shadow-md transition-all"
                    >
                      <span>Masuk ke Portal Calon Siswa</span>
                      <FaArrowRight className="text-xs" />
                    </Link>
                  </div>
                </div>
              ) : (
                <div className="p-5 bg-amber-50/70 border border-amber-300/80 rounded-2xl flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-amber-900">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-full bg-amber-100 text-amber-600 flex items-center justify-center shrink-0">
                      <FaClock className="text-base animate-spin" />
                    </div>
                    <div>
                      <span className="text-[11px] font-black uppercase tracking-wider px-2 py-0.5 rounded-full bg-amber-200 text-amber-950 inline-block mb-0.5">
                        Status: MENUNGGU PEMBAYARAN
                      </span>
                      <p className="text-xs text-amber-800">
                        Sistem memantau webhook BRI SNAP secara otomatis setiap beberapa detik.
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={isChecking}
                    onClick={handleCekPembayaran}
                    className="px-4 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-bold text-xs shadow-xs cursor-pointer shrink-0 disabled:opacity-50 inline-flex items-center justify-center gap-2"
                  >
                    <FaSyncAlt className={isChecking ? 'animate-spin' : ''} />
                    <span>{isChecking ? 'Mengecek ke BRI...' : 'Cek Status Pembayaran'}</span>
                  </button>
                </div>
              )}

              {checkMsg && !isPaid && (
                <p className="text-xs font-semibold text-amber-900 bg-amber-50 border border-amber-200 px-3.5 py-2.5 rounded-xl">
                  {checkMsg}
                </p>
              )}
            </div>
          </div>

          <div className="pt-6 border-t border-gray-100 text-center">
            <Link
              to="/"
              className="text-xs sm:text-sm text-gray-500 hover:text-gray-800 font-semibold transition-colors"
            >
              ← Kembali ke Halaman Utama
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
