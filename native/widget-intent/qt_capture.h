#pragma once

#include <QByteArray>

class QWidget;

// Capture a bounded, read-only semantic description of a Qt Widgets tree.
// Throws std::invalid_argument when the tree is invalid or exceeds its budget.
QByteArray ozmaQtCapture(QWidget *root);
QByteArray ozmaQtIntent(QWidget *root, const QByteArray &appId);
