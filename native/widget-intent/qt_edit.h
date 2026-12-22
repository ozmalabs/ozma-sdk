#pragma once

#include <QByteArray>
#include <QWidget>

#include <functional>

using OzmaQtProposal = std::function<void(const QByteArray &)>;

// Creates a native editor for a canonical table, tree, or document model.
// Returns nullptr when validation or model decoding fails. The returned widget
// is owned by its caller (and owns all of its child widgets).
QWidget *ozmaQtEdit(const QByteArray &model, OzmaQtProposal emitProposal);
