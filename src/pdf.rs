//! The subset of Poppler's GLib API used by the viewer.
//! Both documents and pages are reference-counted GObjects.

use std::{ffi::c_char, path::Path, ptr};

use gtk::{
    cairo, gio,
    glib::{self, gobject_ffi::GObject, translate::from_glib_full},
    prelude::*,
};

// Link against the Linux runtime ABI without requiring the Poppler C headers.
#[link(name = "libpoppler-glib.so.8", kind = "dylib", modifiers = "+verbatim")]
unsafe extern "C" {
    fn poppler_document_new_from_file(
        uri: *const c_char,
        password: *const c_char,
        error: *mut *mut glib::ffi::GError,
    ) -> *mut GObject;
    fn poppler_document_get_n_pages(document: *mut GObject) -> i32;
    fn poppler_document_get_page(document: *mut GObject, index: i32) -> *mut GObject;
    fn poppler_page_get_size(page: *mut GObject, width: *mut f64, height: *mut f64);
    fn poppler_page_render(page: *mut GObject, context: *mut cairo::ffi::cairo_t);
}

#[derive(Clone)]
pub struct Document(glib::Object);

pub struct Page(glib::Object);

impl Document {
    pub fn open(path: &Path) -> Result<Self, String> {
        let uri = gio::File::for_path(path).uri();
        let mut error = ptr::null_mut();
        // SAFETY: URI is NUL-terminated and lives through the call. Poppler
        // transfers ownership of either the error or the document to us.
        let object: Option<glib::Object> = unsafe {
            let raw = poppler_document_new_from_file(uri.as_ptr(), ptr::null(), &mut error);
            if !error.is_null() {
                let error: glib::Error = from_glib_full(error);
                return Err(error.to_string());
            }
            from_glib_full(raw)
        };
        let document = Self(object.ok_or("cannot open PDF")?);
        if document.page_count() <= 0 {
            return Err("PDF has no pages".into());
        }
        Ok(document)
    }

    pub fn page_count(&self) -> i32 {
        // SAFETY: self owns a live PopplerDocument.
        unsafe { poppler_document_get_n_pages(self.0.as_ptr()) }
    }

    pub fn page(&self, index: i32) -> Option<Page> {
        // SAFETY: self owns the document. The result is a new reference or null.
        unsafe {
            let page: Option<glib::Object> =
                from_glib_full(poppler_document_get_page(self.0.as_ptr(), index));
            page.map(Page)
        }
    }
}

impl Page {
    pub fn size(&self) -> (f64, f64) {
        let (mut width, mut height) = (0.0, 0.0);
        // SAFETY: page is live and both output pointers are writable.
        unsafe { poppler_page_get_size(self.0.as_ptr(), &mut width, &mut height) };
        (width, height)
    }

    pub fn render(&self, context: &cairo::Context) {
        // SAFETY: Poppler borrows the page and Cairo context for this call.
        unsafe { poppler_page_render(self.0.as_ptr(), context.to_raw_none()) }
    }
}
