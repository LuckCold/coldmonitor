"""Tela ligada/desligada e tempo sem uso (para a estimativa de energia).

- Tela: o Windows avisa quando o monitor liga, apaga ou escurece (GUID_CONSOLE_DISPLAY_STATE),
  por PowerSettingRegisterNotification com callback (nao precisa de janela).
- Sem uso: segundos desde a ultima tecla/mouse (GetLastInputInfo).
"""
import ctypes
import ctypes.wintypes as wt


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]


# {6FE69556-704A-47A0-8F24-C28D936FDA47}
_GUID_DISPLAY = _GUID(0x6FE69556, 0x704A, 0x47A0, (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))
_PBT_POWERSETTINGCHANGE = 0x8013
_DEVICE_NOTIFY_CALLBACK = 2


class _POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [("PowerSetting", _GUID), ("DataLength", wt.DWORD), ("Data", wt.DWORD)]


_CALLBACK = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p, wt.ULONG, ctypes.c_void_p)


class _PARAMS(ctypes.Structure):
    _fields_ = [("Callback", _CALLBACK), ("Context", ctypes.c_void_p)]


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


class EstadoTela:
    def __init__(self):
        self.estado = 1          # 0 apagada, 1 ligada, 2 escurecida
        self.monitorado = False  # False: o Windows nao aceitou o registro (fica "ligada")
        self._handle = ctypes.c_void_p()
        self._cb = _CALLBACK(self._ao_mudar)  # guardar a referencia: senao o callback e coletado
        self._params = _PARAMS(self._cb, None)
        try:
            r = ctypes.windll.powrprof.PowerSettingRegisterNotification(
                ctypes.byref(_GUID_DISPLAY), _DEVICE_NOTIFY_CALLBACK, ctypes.byref(self._params),
                ctypes.byref(self._handle))
            self.monitorado = r == 0
        except (OSError, AttributeError):
            pass

    def _ao_mudar(self, contexto, tipo, dados):
        try:
            if tipo == _PBT_POWERSETTINGCHANGE and dados:
                self.estado = _POWERBROADCAST_SETTING.from_address(dados).Data
        except Exception:
            pass
        return 0

    @property
    def ligada(self):
        return self.estado != 0

    @staticmethod
    def segundos_sem_uso():
        info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        return max(0, (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000

    def fechar(self):
        if self._handle:
            try:
                ctypes.windll.powrprof.PowerSettingUnregisterNotification(self._handle)
            except OSError:
                pass
            self._handle = ctypes.c_void_p()
