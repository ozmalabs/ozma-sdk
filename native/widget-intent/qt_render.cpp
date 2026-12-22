#include "qt_render.h"
#include "ozma_widget.h"
#include "qt_capture.h"

#include <QAbstractButton>
#include <QApplication>
#include <QComboBox>
#include <QDialog>
#include <QEvent>
#include <QFormLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMenu>
#include <QPlainTextEdit>
#include <QProgressBar>
#include <QPushButton>
#include <QSlider>
#include <QTableWidget>
#include <QTextEdit>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <QWidget>

#include <memory>
#include <stdexcept>
#include <unordered_map>
#include <utility>

namespace {
using JsonPtr = std::unique_ptr<char, decltype(&ozma_widget_free)>;

QString stringField(const QJsonObject &o, const char *key) {
  return o.value(QLatin1String(key)).toString();
}

QWidget *makeWidget(const QJsonObject &node, QWidget *parent,
                    const OzmaQtDispatch &dispatch) {
  const QString role = stringField(node, "role");
  const QString id = stringField(node, "id");
  const QString label = stringField(node, "label");
  QWidget *w = nullptr;
  if (role == QLatin1String("window")) {
    auto *dialog = new QDialog(parent);
    dialog->setWindowTitle(label);
    w = dialog;
  } else if (role == QLatin1String("group")) {
    w = new QWidget(parent);
  } else if (role == QLatin1String("label")) {
    auto *v = new QLabel(label, parent);
    v->setTextFormat(Qt::PlainText);
    w = v;
  } else if (role == QLatin1String("button")) {
    auto *v = new QPushButton(label, parent);
    if (dispatch)
      QObject::connect(v, &QPushButton::clicked, v, [v, id, dispatch] {
        if (v->isEnabled() && v->isVisible())
          dispatch(id, QStringLiteral("activate"), QString());
      });
    w = v;
  } else if (role == QLatin1String("toggle")) {
    auto *v = new QPushButton(label, parent);
    v->setCheckable(true);
    if (dispatch)
      QObject::connect(v, &QPushButton::toggled, v, [v, id, dispatch](bool on) {
        if (v->isEnabled() && v->isVisible())
          dispatch(id, QStringLiteral("toggle"),
                   on ? QStringLiteral("true") : QStringLiteral("false"));
      });
    w = v;
  } else if (role == QLatin1String("text-input")) {
    auto *v = new QLineEdit(parent);
    v->setPlaceholderText(label);
    if (dispatch)
      QObject::connect(v, &QLineEdit::returnPressed, v, [v, id, dispatch] {
        if (v->isEnabled() && v->isVisible() &&
            v->echoMode() == QLineEdit::Normal)
          dispatch(id, QStringLiteral("submit"), v->text());
      });
    w = v;
  } else if (role == QLatin1String("range"))
    w = new QSlider(Qt::Horizontal, parent);
  else if (role == QLatin1String("choice"))
    w = new QComboBox(parent);
  else if (role == QLatin1String("progress"))
    w = new QProgressBar(parent);
  else if (role == QLatin1String("list"))
    w = new QListWidget(parent);
  else if (role == QLatin1String("text-area"))
    w = new QPlainTextEdit(parent);
  else if (role == QLatin1String("tree"))
    w = new QTreeWidget(parent);
  else if (role == QLatin1String("table"))
    w = new QTableWidget(parent);
  else if (role == QLatin1String("menu")) {
    w = new QMenu(label, parent);
  } else {
    throw std::invalid_argument("unsupported widget role");
  }
  w->setObjectName(id);
  if (role == "text-input" || role == "button" || role == "toggle")
    w->setAccessibleName(label.isEmpty() ? id : label);
  w->setEnabled(node.value(QStringLiteral("enabled")).toBool(true));
  if (parent)
    w->setVisible(node.value(QStringLiteral("visible")).toBool(true));
  return w;
}
} // namespace

namespace {
QJsonDocument validatedDocument(const QByteArray &data) {
  if (data.contains('\0'))
    throw std::invalid_argument("embedded null");
  JsonPtr validated(ozma_widget_validate(data.constData()), ozma_widget_free);
  if (!validated)
    throw std::invalid_argument("invalid widget inventory");
  QJsonDocument doc = QJsonDocument::fromJson(QByteArray(validated.get()));
  if (!doc.isArray() || doc.array().isEmpty())
    throw std::invalid_argument("invalid validated inventory");
  return doc;
}

QByteArray intent(QWidget *root, const QByteArray &appId) {
  return ozmaQtIntent(root, appId);
}

class MetadataWatch final : public QObject {
public:
  MetadataWatch(QWidget *root, QByteArray appId,
                std::function<void(const QByteArray &)> callback)
      : QObject(root), root_(root), appId_(std::move(appId)),
        callback_(std::move(callback)) {
    timer_.setSingleShot(true);
    timer_.setInterval(0);
    timer_.setParent(this);
    QObject::connect(&timer_, &QTimer::timeout, this, [this] {
      if (!root_ || !callback_)
        return;
      QByteArray snapshot;
      try {
        snapshot = intent(root_, appId_);
      } catch (...) {
        return;
      }
      if (snapshot != last_) {
        last_ = snapshot;
        auto send = callback_;
        send(snapshot);
      }
    });
    last_ = intent(root_, appId_);
    root_->installEventFilter(this);
    for (auto *child : root_->findChildren<QWidget *>())
      child->installEventFilter(this);
  }

protected:
  bool eventFilter(QObject *, QEvent *event) override {
    switch (event->type()) {
    case QEvent::ChildAdded:
    case QEvent::ChildRemoved:
    case QEvent::ParentChange:
    case QEvent::Show:
    case QEvent::Hide:
    case QEvent::EnabledChange:
    case QEvent::UpdateRequest:
    case QEvent::WindowTitleChange:
    case QEvent::LayoutRequest:
    case QEvent::DynamicPropertyChange:
      if (!timer_.isActive())
        timer_.start();
      break;
    default:
      break;
    }
    return false;
  }

private:
  QWidget *root_;
  QByteArray appId_, last_;
  std::function<void(const QByteArray &)> callback_;
  QTimer timer_;
};
} // namespace

bool ozmaQtUpdate(QWidget *root, const QByteArray &before,
                  const QByteArray &after) {
  if (!root)
    return false;
  try {
    const QJsonDocument oldDoc = validatedDocument(before);
    const QJsonDocument newDoc = validatedDocument(after);
    auto identity = [](const QByteArray &raw) {
      return QJsonDocument::fromJson(raw)
          .object()["application"]
          .toObject()["app_id"]
          .toString();
    };
    const QString appId = identity(before);
    if (appId.isEmpty() || identity(after) != appId ||
        validatedDocument(intent(root, appId.toUtf8())) != oldDoc)
      return false;
    const QJsonArray oldNodes = oldDoc.array(), newNodes = newDoc.array();
    if (oldNodes.size() != newNodes.size())
      return false;
    for (int i = 0; i < oldNodes.size(); ++i) {
      const QJsonObject a = oldNodes.at(i).toObject(),
                        b = newNodes.at(i).toObject();
      if (a.value("id") != b.value("id") ||
          a.value("parent") != b.value("parent") ||
          a.value("role") != b.value("role"))
        return false;
      const QString id = a.value("id").toString(),
                    role = a.value("role").toString();
      QWidget *w =
          root->objectName() == id ? root : root->findChild<QWidget *>(id);
      if (!w || (role == "label" && !qobject_cast<QLabel *>(w)) ||
          ((role == "button" || role == "toggle") &&
           !qobject_cast<QAbstractButton *>(w)) ||
          (role == "text-input" && !qobject_cast<QLineEdit *>(w)) ||
          (role == "menu" && !qobject_cast<QMenu *>(w)))
        return false;
      if (a.value("label") != b.value("label") && role != "window" &&
          role != "label" && role != "button" && role != "toggle" &&
          role != "text-input" && role != "menu")
        return false;
      for (const QString &key : b.keys())
        if (key != "id" && key != "parent" && key != "role" && key != "label" &&
            key != "enabled" && key != "visible" &&
            a.value(key) != b.value(key))
          return false;
      for (const QString &key : a.keys())
        if (!b.contains(key) && key != "label" && key != "enabled" &&
            key != "visible")
          return false;
    }
    // All mutations happen only after the full inventory has passed preflight.
    for (int i = 0; i < newNodes.size(); ++i) {
      const QJsonObject a = oldNodes.at(i).toObject(),
                        b = newNodes.at(i).toObject();
      const QString id = b.value("id").toString(),
                    role = b.value("role").toString();
      QWidget *w =
          root->objectName() == id ? root : root->findChild<QWidget *>(id);
      if (a.value("label") != b.value("label")) {
        const QString label = b.value("label").toString();
        if (role == "text-input" || role == "button" || role == "toggle")
          w->setAccessibleName(label.isEmpty() ? id : label);
        if (role == "window")
          w->setWindowTitle(label);
        else if (role == "label") {
          auto *l = static_cast<QLabel *>(w);
          l->setTextFormat(Qt::PlainText);
          l->setText(label);
        } else if (role == "button" || role == "toggle")
          static_cast<QAbstractButton *>(w)->setText(label);
        else if (role == "text-input")
          static_cast<QLineEdit *>(w)->setPlaceholderText(label);
        else if (role == "menu")
          static_cast<QMenu *>(w)->setTitle(label);
      }
      if (a.value("enabled") != b.value("enabled"))
        w->setEnabled(b.value("enabled").toBool(true));
      if (a.value("visible") != b.value("visible"))
        w->setVisible(b.value("visible").toBool(true));
    }
    return true;
  } catch (...) {
    return false;
  }
}

QObject *ozmaQtWatch(QWidget *root, const QByteArray &appId,
                     std::function<void(const QByteArray &)> changed) {
  if (!root || !changed)
    return nullptr;
  try {
    return new MetadataWatch(root, appId, std::move(changed));
  } catch (...) {
    return nullptr;
  }
}

QWidget *ozmaQtRender(const QByteArray &records, OzmaQtDispatch dispatch) {
  if (records.contains('\0'))
    throw std::invalid_argument("embedded null");
  JsonPtr validated(ozma_widget_validate(records.constData()),
                    ozma_widget_free);
  if (!validated)
    throw std::invalid_argument("invalid widget inventory");
  const QJsonDocument doc =
      QJsonDocument::fromJson(QByteArray(validated.get()));
  if (!doc.isArray())
    throw std::invalid_argument("invalid validated inventory");

  std::unique_ptr<QWidget> root;
  std::unordered_map<std::string, QWidget *> widgets;
  const QJsonArray nodes = doc.array();
  for (const QJsonValue &value : nodes) {
    if (!value.isObject())
      throw std::invalid_argument("invalid widget node");
    const QJsonObject node = value.toObject();
    const QString id = stringField(node, "id");
    QWidget *parent = nullptr;
    const QJsonValue parentValue = node.value(QStringLiteral("parent"));
    if (!parentValue.isNull()) {
      const auto it =
          widgets.find(parentValue.toString().toUtf8().toStdString());
      if (it == widgets.end())
        throw std::invalid_argument("invalid widget parent");
      parent = it->second;
    }
    QWidget *w = makeWidget(node, parent, dispatch);
    if (!root)
      root.reset(w);
    if (parent) {
      auto *layout = parent->layout();
      if (!layout) {
        auto *box = new QVBoxLayout(parent);
        box->setContentsMargins(0, 0, 0, 0);
        layout = box;
      }
      layout->addWidget(w);
    }
    widgets.emplace(id.toUtf8().toStdString(), w);
  }
  if (!root)
    throw std::invalid_argument("empty widget inventory");
  root->setVisible(nodes.first().toObject()["visible"].toBool());
  return root.release();
}
#ifdef OZMA_FIXTURE
#include "qt_capture.h"
#include <QApplication>
#include <iostream>
int main(int argc, char **argv) {
  QApplication app(argc, argv);
  std::string raw;
  std::getline(std::cin, raw, '\0');
  int events = 0;
  std::unique_ptr<QWidget> root(ozmaQtRender(
      QByteArray::fromStdString(raw),
      [&](const QString &id, const QString &event, const QString &) {
        events += id == "save" && event == "activate" ? 1 : 100;
      }));
  auto *button = root->findChild<QPushButton *>("save");
  if (!button || events)
    return 1;
  button->click();
  if (events != 1)
    return 1;
  auto *entry = root->findChild<QLineEdit *>("name");
  entry->setText("draft");
  entry->setSelection(1, 2);
  auto *title = root->findChild<QLabel *>("title");
  title->setText("Updated");
  auto updated = ozmaQtIntent(root.get(), "editor");
  title->setText("Title");
  auto base = ozmaQtIntent(root.get(), "editor");
  int changes = 0;
  auto *watch = ozmaQtWatch(root.get(), "editor", [&](const QByteArray &v) {
    changes += v == updated ? 1 : 100;
  });
  if (!watch || !ozmaQtUpdate(root.get(), base, updated) ||
      ozmaQtUpdate(root.get(), base, updated))
    return 2;
  for (int i = 0; i < 5; ++i)
    app.processEvents();
  delete watch;
  if (changes != 1 || entry->selectedText() != "ra" ||
      entry != root->findChild<QLineEdit *>("name") || events != 1 ||
      !ozmaQtUpdate(root.get(), updated, base))
    return 3;
  std::cout << ozmaQtIntent(root.get(), "editor").constData() << std::endl;
}
#endif
