"""MonitorIP en fenêtre : démarre le serveur local et l'affiche sans navigateur."""
import os
import subprocess
import sys
import threading

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import paths

NAME = "MonitorIP"
ICON = os.path.join(BASE, "static", "icon.png")


def sandbox_available():
    """Certaines distributions (Ubuntu 24.04…) interdisent le bac à sable de Chromium."""
    if sys.platform != "linux":
        return True
    if os.geteuid() == 0:
        return False
    test = "import os; os.unshare(os.CLONE_NEWUSER); os.unshare(os.CLONE_NEWPID)"
    return subprocess.run([sys.executable, "-I", "-c", test], capture_output=True).returncode == 0


def main():
    data = paths.data_dir()
    if sys.stderr is None or not sys.stderr.isatty():
        sys.stdout = sys.stderr = open(os.path.join(data, "journal.txt"), "w", encoding="utf-8", buffering=1)
    # Sans danger ici : la fenêtre n'affiche que la page locale, tout le reste est bloqué.
    if not sandbox_available():
        os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MonitorIP")

    from PySide6.QtCore import QLibraryInfo, QLockFile, QStandardPaths, QTranslator, QUrl
    from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWebEngineCore import (QWebEngineDownloadRequest, QWebEnginePage, QWebEngineProfile,
                                         QWebEngineUrlRequestInterceptor)
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox

    qt = QApplication([NAME])
    qt.setApplicationDisplayName(NAME)
    qt.setDesktopFileName("monitorip")
    qt.setWindowIcon(QIcon(ICON))
    tr = QTranslator()
    if tr.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        qt.installTranslator(tr)

    # Une seule fenêtre à la fois : un second lancement ramène la première devant.
    pipe = "monitorip-" + "".join(c for c in os.path.normcase(data) if c.isalnum())[-60:]
    lock = QLockFile(os.path.join(data, "application.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(200):
        s = QLocalSocket()
        s.connectToServer(pipe)
        if s.waitForConnected(1000):
            s.disconnectFromServer()
        else:
            QMessageBox.warning(None, NAME, "L'application est déjà ouverte.")
        return 0

    import app
    try:
        server = app.make_server(paths.database(), 0)
    except Exception as e:
        QMessageBox.critical(None, NAME, f"Impossible d'ouvrir les données dans {data} :\n{e}")
        raise
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = QUrl(f"http://127.0.0.1:{server.server_address[1]}/")
    local = lambda u: (u.scheme(), u.host(), u.port()) == ("http", home.host(), home.port())

    def outside(url):
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    class OnlyLocal(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            if not local(info.requestUrl()) and info.requestUrl().scheme() not in ("data", "blob"):
                info.block(True)

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, url, kind, main_frame):
            return local(url)

        def javaScriptConfirm(self, origin, text):
            box = QMessageBox(QMessageBox.Icon.Question, NAME, text, parent=view)
            yes = box.addButton("Confirmer", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole))
            box.exec()
            return box.clickedButton() is yes

        def javaScriptConsoleMessage(self, level, text, line, source):
            print(f"[page:{line}] {text}")

    class View(QWebEngineView):
        def contextMenuEvent(self, event):
            menu, act = QMenu(self), QWebEnginePage.WebAction
            for label, action in (("Copier", act.Copy), ("Coller", act.Paste), ("Tout sélectionner", act.SelectAll)):
                item = menu.addAction(label)
                item.setEnabled(self.page().action(action).isEnabled())
                item.triggered.connect(lambda _=False, a=action: self.page().triggerAction(a))
            menu.exec(event.globalPos())

    view = View()
    profile = QWebEngineProfile(view)  # profil en mémoire : rien n'est laissé sur le disque
    filt = OnlyLocal(profile)
    profile.setUrlRequestInterceptor(filt)
    page = Page(profile, view)
    page.newWindowRequested.connect(lambda r: outside(r.requestedUrl()))  # interface web d'une caméra

    def download(item):
        docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        path, _ = QFileDialog.getSaveFileName(view, "Enregistrer l'export Excel",
                                              os.path.join(docs, item.suggestedFileName()), "Excel (*.xlsx)")
        if not path:
            return item.cancel()
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        item.setDownloadDirectory(os.path.dirname(path))
        item.setDownloadFileName(os.path.basename(path))

        def done():
            state = QWebEngineDownloadRequest.DownloadState
            if item.state() == state.DownloadCompleted:
                box = QMessageBox(QMessageBox.Icon.Information, NAME, f"Export enregistré :\n{path}", parent=view)
                show = box.addButton("Ouvrir", QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Fermer", QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is show:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            elif item.state() == state.DownloadInterrupted:
                QMessageBox.warning(view, NAME, "Export impossible : " + item.interruptReasonString())
        item.isFinishedChanged.connect(done)
        item.accept()

    profile.downloadRequested.connect(download)
    view.setPage(page)
    view.setWindowTitle(NAME)
    view.resize(1280, 820)
    QShortcut(QKeySequence("F5"), view, view.reload)

    def raise_window():
        view.setWindowState(view.windowState() & ~view.windowState().WindowMinimized)
        view.show()
        view.raise_()
        view.activateWindow()

    QLocalServer.removeServer(pipe)
    single = QLocalServer()
    single.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    single.newConnection.connect(lambda: (single.nextPendingConnection().deleteLater(), raise_window()))
    single.listen(pipe)

    view.load(home)
    view.show()
    if os.environ.get("APPIMAGE"):
        import linux_menu
        linux_menu.offer(view, NAME)

    shot = os.environ.get("MONITORIP_CAPTURE")  # contrôle automatique après fabrication
    if shot:
        from PySide6.QtCore import QTimer
        def capture(ok):
            QTimer.singleShot(2500, lambda: page.runJavaScript(
                "document.querySelector('#main').innerText",
                lambda text: (print("CHARGEMENT", ok, repr(text)), view.grab().save(shot), qt.quit())))
        view.loadFinished.connect(capture)
    code = qt.exec()
    view.setPage(None)
    page.deleteLater()
    return code


if __name__ == "__main__":
    sys.exit(main())
