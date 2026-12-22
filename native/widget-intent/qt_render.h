#pragma once

#include <QByteArray>
#include <QString>
#include <functional>

class QWidget;

using OzmaQtDispatch = std::function<void(const QString &, const QString &, const QString &)>;

// Render complete inspection records returned by ozmaQtIntent. The caller owns the
// returned top-level widget and is responsible for its lifetime.
QWidget *ozmaQtRender(const QByteArray &records, OzmaQtDispatch dispatch = {});
