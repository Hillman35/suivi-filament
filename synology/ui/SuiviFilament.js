/* Fenêtre de DSM qui affiche la page de l'application, sur la même adresse que DSM :
   elle fonctionne donc aussi par QuickConnect, qui bloque les liens vers un autre port. */
Ext.ns("SYNO.SDS.SuiviFilament");

Ext.define("SYNO.SDS.SuiviFilament.Application", {
    extend: "SYNO.SDS.AppInstance",
    appWindowName: "SYNO.SDS.SuiviFilament.AppWindow",
    constructor: function () {
        this.callParent(arguments);
    }
});

Ext.define("SYNO.SDS.SuiviFilament.AppWindow", {
    extend: "SYNO.SDS.AppWindow",
    constructor: function (config) {
        var session = (window.SYNO && SYNO.SDS && SYNO.SDS.Session) || {};
        // Adresse différente à chaque ouverture : le navigateur ne ressort pas la page d'une ancienne version.
        var url = "/webman/3rdparty/SuiviFilament/index.html?t=" + Date.now();
        if (session.SynoToken) {
            url += "&SynoToken=" + encodeURIComponent(session.SynoToken);
        }
        this.callParent([Ext.apply({
            title: "Suivi filament",
            width: 1120,
            height: 760,
            minWidth: 420,
            minHeight: 480,
            resizable: true,
            maximizable: true,
            minimizable: true,
            layout: "fit",
            items: [new Ext.Panel({
                border: false,
                layout: "fit",
                html: '<iframe title="Suivi filament" src="' + url + '" style="width:100%;height:100%;border:0;display:block"></iframe>'
            })]
        }, config || {})]);
    }
});
