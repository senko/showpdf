mod pdf;

use std::{cell::Cell, env, path::Path, rc::Rc};

use gtk::{cairo, gdk::Key, gio, glib, prelude::*};
use pdf::Document;

fn main() -> glib::ExitCode {
    let mut args = env::args_os().skip(1);
    let (Some(file), None) = (args.next(), args.next()) else {
        eprintln!("Usage: showpdf FILE.pdf");
        return glib::ExitCode::FAILURE;
    };
    let path = Path::new(&file);
    let document = match Document::open(path) {
        Ok(document) => document,
        Err(error) => {
            eprintln!("showpdf: {}: {error}", path.display());
            return glib::ExitCode::FAILURE;
        }
    };

    let app = gtk::Application::new(None::<&str>, gio::ApplicationFlags::NON_UNIQUE);
    app.connect_activate(move |app| show(app, document.clone()));
    app.run_with_args(&["showpdf"])
}

fn show(app: &gtk::Application, document: Document) {
    let area = gtk::DrawingArea::new();
    let window = gtk::ApplicationWindow::builder()
        .application(app)
        .title("showpdf")
        .decorated(false)
        .default_width(960)
        .default_height(720)
        .child(&area)
        .build();

    let last = document.page_count() - 1;
    let current = Rc::new(Cell::new(0));
    let index = current.clone();
    area.set_draw_func(move |_, cr, width, height| {
        let Some(page) = document.page(index.get()) else {
            eprintln!("showpdf: cannot read page {}", index.get() + 1);
            return;
        };
        if let Err(error) = draw(cr, &page, width, height) {
            eprintln!("showpdf: {error}");
        }
    });

    let keys = gtk::EventControllerKey::new();
    let weak_window = window.downgrade();
    keys.connect_key_pressed(move |_, key, _, _| {
        if matches!(key, Key::Escape | Key::q) {
            if let Some(window) = weak_window.upgrade() {
                window.close();
            }
        } else if let Some(next) = navigate(key, current.get(), last) {
            if current.replace(next) != next {
                area.queue_draw();
            }
        } else {
            return glib::Propagation::Proceed;
        }
        glib::Propagation::Stop
    });
    window.add_controller(keys);
    window.present();
}

fn navigate(key: Key, current: i32, last: i32) -> Option<i32> {
    match key {
        Key::Left | Key::Up | Key::Page_Up => Some((current - 1).max(0)),
        Key::Right | Key::Down | Key::Page_Down => Some((current + 1).min(last)),
        Key::Home => Some(0),
        Key::End => Some(last),
        _ => None,
    }
}

fn fit((w, h): (f64, f64), width: i32, height: i32) -> (f64, f64, f64) {
    let (width, height) = (f64::from(width), f64::from(height));
    let scale = (width / w).min(height / h);
    let x = (width - w * scale) / 2.0;
    let y = (height - h * scale) / 2.0;
    (x, y, scale)
}

fn draw(
    cr: &cairo::Context,
    page: &pdf::Page,
    width: i32,
    height: i32,
) -> Result<(), cairo::Error> {
    cr.set_source_rgb(0.0, 0.0, 0.0);
    cr.paint()?;

    let (w, h) = page.size();
    let (x, y, scale) = fit((w, h), width, height);
    cr.translate(x, y);
    cr.scale(scale, scale);
    cr.rectangle(0.0, 0.0, w, h);
    cr.clip();
    // Unpainted PDF regions represent white paper.
    cr.set_source_rgb(1.0, 1.0, 1.0);
    cr.paint()?;
    page.render(cr);
    cr.status()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fit_preserves_aspect_and_centers_both_orientations() {
        assert_eq!(fit((300., 600.), 800, 600), (250., 0., 1.));
        assert_eq!(fit((600., 300.), 300, 400), (0., 125., 0.5));
        assert_eq!(fit((400., 300.), 800, 600), (0., 0., 2.));
        assert_eq!(fit((200., 100.), 401, 200), (0.5, 0., 2.));
    }

    #[test]
    fn navigation_stops_at_both_ends() {
        for key in [Key::Left, Key::Up, Key::Page_Up] {
            assert_eq!(navigate(key, 0, 3), Some(0));
            assert_eq!(navigate(key, 2, 3), Some(1));
        }
        for key in [Key::Right, Key::Down, Key::Page_Down] {
            assert_eq!(navigate(key, 1, 3), Some(2));
            assert_eq!(navigate(key, 3, 3), Some(3));
        }
        assert_eq!(navigate(Key::Home, 3, 3), Some(0));
        assert_eq!(navigate(Key::End, 0, 3), Some(3));
        assert_eq!(navigate(Key::End, 3, 3), Some(3));
        assert_eq!(navigate(Key::space, 1, 3), None);
    }

    #[test]
    fn single_page_stays_visible() {
        for key in [Key::Left, Key::Right, Key::Home, Key::End] {
            assert_eq!(navigate(key, 0, 0), Some(0));
        }
    }
}
