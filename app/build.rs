//! Incrusta el manifiesto, el icono de la extension y los datos de version en el ejecutable.

use std::{env, fs, path::Path};

const ICON_SIZES: [u8; 3] = [16, 48, 128];
const MANIFEST: &str = r#"<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
<trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
<requestedExecutionLevel level="asInvoker" uiAccess="false"/>
</requestedPrivileges></security></trustInfo>
<dependency><dependentAssembly>
<assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0"
 processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
</dependentAssembly></dependency>
<application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
<dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
</windowsSettings></application>
</assembly>"#;

/// Un .ico es una tabla seguida de las imagenes, que pueden ser PNG tal cual.
fn build_icon() -> Vec<u8> {
    let images = ICON_SIZES.map(|size| {
        let path = format!("../extension/icons/icon{size}.png");
        println!("cargo:rerun-if-changed={path}");
        fs::read(path).expect("falta un icono de la extension")
    });
    let mut icon = vec![0, 0, 1, 0, images.len() as u8, 0];
    let mut offset = 6 + 16 * images.len();
    for (size, image) in ICON_SIZES.iter().zip(&images) {
        icon.extend([*size, *size, 0, 0, 1, 0, 32, 0]);
        icon.extend((image.len() as u32).to_le_bytes());
        icon.extend((offset as u32).to_le_bytes());
        offset += image.len();
    }
    icon.extend(images.concat());
    icon
}

fn main() {
    let icon_path = Path::new(&env::var("OUT_DIR").unwrap()).join("app.ico");
    fs::write(&icon_path, build_icon()).unwrap();
    winresource::WindowsResource::new()
        .set_icon_with_id(icon_path.to_str().unwrap(), "1")
        .set_manifest(MANIFEST)
        .set("ProductName", "YT-Download")
        .set("FileDescription", "Descarga videos de YouTube para la extensión YT-Download")
        .set("CompanyName", "FranciscoFdez05")
        .set("LegalCopyright", "© 2026 FranciscoFdez05")
        .set("InternalName", "YT-Download")
        .set("OriginalFilename", "YT-Download.exe")
        .set_language(0x0C0A)
        .compile()
        .expect("no se pudo compilar el recurso de Windows");
}
