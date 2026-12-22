#pragma once

#include <QByteArray>
#include <QObject>
#include <QString>
#include <functional>

class QWidget;

using OzmaQtDispatch =
    std::function<void(const QString &, const QString &, const QString &)>;

// Render complete inspection records returned by ozmaQtIntent. The caller owns
// the returned top-level widget and is responsible for its lifetime.
QWidget *ozmaQtRender(const QByteArray &records, OzmaQtDispatch dispatch = {});
bool ozmaQtUpdate(QWidget *root, const QByteArray &before,
                  const QByteArray &after);
QObject *ozmaQtWatch(QWidget *root, const QByteArray &appId,
                     std::function<void(const QByteArray &)> changed);
