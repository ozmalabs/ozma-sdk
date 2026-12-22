#include "qt_edit.h"

#include "ozma_widget.h"

#include <QFont>
#include <QGridLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QTreeWidget>
#include <QTreeWidgetItem>
#include <QVBoxLayout>
#include <QWidget>

#include <memory>
#include <utility>

namespace {
using JsonPtr = std::unique_ptr<char, decltype(&ozma_widget_free)>;

QByteArray proposal(const QJsonObject &object) {
  return QJsonDocument(object).toJson(QJsonDocument::Compact);
}

void setAccessible(QWidget *widget, const QString &name) {
  widget->setAccessibleName(name);
}

QWidget *editTable(const QJsonObject &model,
                   const OzmaQtProposal &sendProposal) {
  auto *root = new QWidget;
  auto *layout = new QGridLayout(root);
  const QJsonArray columns = model.value(QStringLiteral("columns")).toArray();
  const QJsonArray rows = model.value(QStringLiteral("rows")).toArray();
  for (int c = 0; c < columns.size(); ++c) {
    auto *header = new QLabel(root);
    header->setTextFormat(Qt::PlainText);
    header->setText(columns.at(c).toString());
    header->setObjectName(QStringLiteral("column-%1").arg(c));
    layout->addWidget(header, 0, c);
  }
  const qint64 revision =
      model.value(QStringLiteral("revision")).toVariant().toLongLong();
  for (int r = 0; r < rows.size(); ++r) {
    const QJsonArray row = rows.at(r).toArray();
    for (int c = 0; c < row.size(); ++c) {
      const QString before = row.at(c).toString();
      auto *entry = new QLineEdit(before, root);
      entry->setObjectName(QStringLiteral("cell-%1-%2").arg(r).arg(c));
      setAccessible(entry, QStringLiteral("Row %1, %2")
                               .arg(r + 1)
                               .arg(columns.at(c).toString()));
      layout->addWidget(entry, r + 1, c);
      QObject::connect(
          entry, &QLineEdit::returnPressed, entry,
          [entry, sendProposal, revision, r, c, before] {
            if (!sendProposal || !entry->isEnabled() || !entry->isVisible() ||
                entry->isReadOnly() || entry->echoMode() != QLineEdit::Normal)
              return;
            QJsonObject p{{QStringLiteral("revision"), revision},
                          {QStringLiteral("op"), QStringLiteral("cell")},
                          {QStringLiteral("row"), r},
                          {QStringLiteral("column"), c},
                          {QStringLiteral("before"), before},
                          {QStringLiteral("value"), entry->text()}};
            sendProposal(proposal(p));
          });
    }
  }
  return root;
}

QWidget *editTree(const QJsonObject &model,
                  const OzmaQtProposal &sendProposal) {
  auto *tree = new QTreeWidget;
  tree->setHeaderHidden(true);
  const qint64 revision =
      model.value(QStringLiteral("revision")).toVariant().toLongLong();
  int index = 0;
  std::function<void(const QJsonArray &, QTreeWidgetItem *)> add =
      [&](const QJsonArray &nodes, QTreeWidgetItem *parent) {
        for (const QJsonValue &value : nodes) {
          const QJsonObject node = value.toObject();
          const QString id = node.value(QStringLiteral("id")).toString();
          const QString before = node.value(QStringLiteral("label")).toString();
          const int current = index++;
          auto *item = new QTreeWidgetItem;
          if (parent)
            parent->addChild(item);
          else
            tree->addTopLevelItem(item);
          auto *entry = new QLineEdit(before, tree);
          entry->setObjectName(QStringLiteral("tree-%1").arg(current));
          setAccessible(entry, QStringLiteral("Tree node %1").arg(id));
          tree->setItemWidget(item, 0, entry);
          QObject::connect(
              entry, &QLineEdit::returnPressed, entry,
              [entry, sendProposal, revision, id, before] {
                if (!sendProposal || !entry->isEnabled() ||
                    !entry->isVisible() || entry->isReadOnly() ||
                    entry->echoMode() != QLineEdit::Normal)
                  return;
                QJsonObject p{{QStringLiteral("revision"), revision},
                              {QStringLiteral("op"), QStringLiteral("rename")},
                              {QStringLiteral("id"), id},
                              {QStringLiteral("before"), before},
                              {QStringLiteral("value"), entry->text()}};
                sendProposal(proposal(p));
              });
          add(node.value(QStringLiteral("children")).toArray(), item);
        }
      };
  add(model.value(QStringLiteral("nodes")).toArray(), nullptr);
  return tree;
}

QWidget *editDocument(const QJsonObject &model,
                      const OzmaQtProposal &sendProposal) {
  auto *root = new QWidget;
  auto *layout = new QVBoxLayout(root);
  const qint64 revision =
      model.value(QStringLiteral("revision")).toVariant().toLongLong();
  const QJsonArray paragraphs =
      model.value(QStringLiteral("paragraphs")).toArray();
  for (int pi = 0; pi < paragraphs.size(); ++pi) {
    auto *line = new QWidget(root);
    auto *lineLayout = new QHBoxLayout(line);
    lineLayout->setContentsMargins(0, 0, 0, 0);
    const QJsonArray runs = paragraphs.at(pi).toArray();
    for (int ri = 0; ri < runs.size(); ++ri) {
      const QJsonObject before = runs.at(ri).toObject();
      auto *entry =
          new QLineEdit(before.value(QStringLiteral("text")).toString(), line);
      entry->setObjectName(QStringLiteral("run-%1-%2").arg(pi).arg(ri));
      setAccessible(
          entry,
          QStringLiteral("Paragraph %1, run %2").arg(pi + 1).arg(ri + 1));
      QFont font = entry->font();
      font.setBold(before.value(QStringLiteral("bold")).toBool());
      font.setItalic(before.value(QStringLiteral("italic")).toBool());
      entry->setFont(font);
      lineLayout->addWidget(entry);
      QObject::connect(
          entry, &QLineEdit::returnPressed, entry,
          [entry, sendProposal, revision, pi, ri, before] {
            if (!sendProposal || !entry->isEnabled() || !entry->isVisible() ||
                entry->isReadOnly() || entry->echoMode() != QLineEdit::Normal)
              return;
            QJsonObject value = before;
            value.insert(QStringLiteral("text"), entry->text());
            QJsonObject p{{QStringLiteral("revision"), revision},
                          {QStringLiteral("op"), QStringLiteral("replace_run")},
                          {QStringLiteral("paragraph"), pi},
                          {QStringLiteral("run"), ri},
                          {QStringLiteral("before"), before},
                          {QStringLiteral("value"), value}};
            sendProposal(proposal(p));
          });
    }
    layout->addWidget(line);
  }
  return root;
}
} // namespace

QWidget *ozmaQtEdit(const QByteArray &model, OzmaQtProposal emitProposal) {
  if (model.contains('\0'))
    return nullptr;
  JsonPtr normalized(ozma_widget_model(model.constData()), ozma_widget_free);
  if (!normalized)
    return nullptr;
  const QJsonDocument doc =
      QJsonDocument::fromJson(QByteArray(normalized.get()));
  if (!doc.isObject())
    return nullptr;
  const QJsonObject object = doc.object();
  const QString type = object.value(QStringLiteral("type")).toString();
  QWidget *root = nullptr;
  if (type == "table")
    root = editTable(object, emitProposal);
  if (type == "tree")
    root = editTree(object, emitProposal);
  if (type == "document")
    root = editDocument(object, emitProposal);
  if (root && !emitProposal)
    for (auto *entry : root->findChildren<QLineEdit *>())
      entry->setReadOnly(true);
  return root;
}
