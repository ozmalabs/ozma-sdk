#include "qt_capture.h"
#include "ozma_widget.h"
#include <memory>

#include <QAbstractButton>
#include <QComboBox>
#include <QDialog>
#include <QGroupBox>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QMainWindow>
#include <QMenu>
#include <QPlainTextEdit>
#include <QProgressBar>
#include <QSlider>
#include <QTableWidget>
#include <QTextEdit>
#include <QTreeWidget>
#include <QListWidget>
#include <QWidget>

#include <stdexcept>
#include <unordered_set>
#include <vector>

namespace {
struct Pending {
    QWidget *widget;
    QString parent;
    int depth;
};

QString generatedId(int ordinal) {
    return QStringLiteral("widget-%1").arg(ordinal);
}
}

QByteArray ozmaQtCapture(QWidget *root) {
    if (!root) throw std::invalid_argument("Qt Widgets root required");

    QJsonArray nodes;
    std::unordered_set<std::string> ids;
    std::vector<Pending> stack{{root, QString(), 0}};
    while (!stack.empty()) {
        const Pending item = stack.back();
        stack.pop_back();
        if (item.depth >= 32 || nodes.size() >= 256)
            throw std::invalid_argument("widget tree exceeds budget");

        QWidget *w = item.widget;
        QString id = w->objectName();
        if (id.isEmpty()) id = generatedId(nodes.size() + 1);
        const auto key = id.toUtf8().toStdString();
        if (!ids.insert(key).second)
            throw std::invalid_argument("duplicate widget name");

        QString role = QStringLiteral("unsupported");
        QString label;
        if (qobject_cast<QMainWindow *>(w) || qobject_cast<QDialog *>(w)) {
            role = QStringLiteral("window");
            label = w->windowTitle();
        } else if (qobject_cast<QLabel *>(w)) {
            role = QStringLiteral("label");
            label = qobject_cast<QLabel *>(w)->text();
        } else if (auto *button = qobject_cast<QAbstractButton *>(w)) {
            role = button->isCheckable() ? QStringLiteral("toggle") : QStringLiteral("button");
            label = button->text();
        } else if (auto *line = qobject_cast<QLineEdit *>(w)) {
            const auto normal = QLineEdit::Normal;
            role = line->echoMode() == normal ? QStringLiteral("text-input") : QStringLiteral("unsupported");
            if (role == QStringLiteral("text-input")) label = line->placeholderText();
        } else if (qobject_cast<QTextEdit *>(w) || qobject_cast<QPlainTextEdit *>(w)) {
            role = QStringLiteral("text-area");
        } else if (qobject_cast<QSlider *>(w)) {
            role = QStringLiteral("range");
        } else if (qobject_cast<QProgressBar *>(w)) {
            role = QStringLiteral("progress");
        } else if (qobject_cast<QListWidget *>(w)) {
            role = QStringLiteral("list");
        } else if (qobject_cast<QComboBox *>(w)) {
            role = QStringLiteral("choice");
        } else if (qobject_cast<QTreeWidget *>(w)) {
            role = QStringLiteral("tree");
        } else if (qobject_cast<QTableWidget *>(w)) {
            role = QStringLiteral("table");
        } else if (qobject_cast<QMenu *>(w)) {
            role = QStringLiteral("menu");
            label = qobject_cast<QMenu *>(w)->title();
        } else if (qobject_cast<QGroupBox *>(w) || typeid(*w) == typeid(QWidget)) {
            role = QStringLiteral("group");
            if (auto *group = qobject_cast<QGroupBox *>(w)) label = group->title();
        }

        QJsonObject node;
        node.insert(QStringLiteral("id"), id);
        node.insert(QStringLiteral("parent"), item.parent.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(item.parent));
        node.insert(QStringLiteral("role"), role);
        node.insert(QStringLiteral("label"), label);
        node.insert(QStringLiteral("visible"), w->isVisible());
        node.insert(QStringLiteral("enabled"), w->isEnabled());
        nodes.append(node);

        const bool leaf = role == QStringLiteral("label") || role == QStringLiteral("button") ||
            role == QStringLiteral("toggle") || role == QStringLiteral("text-input") ||
            role == QStringLiteral("unsupported") || role == QStringLiteral("text-area") ||
            role == QStringLiteral("range") || role == QStringLiteral("progress") ||
            role == QStringLiteral("list") || role == QStringLiteral("choice") ||
            role == QStringLiteral("tree") || role == QStringLiteral("table") ||
            role == QStringLiteral("menu");
        if (leaf) continue;

        const auto children = w->findChildren<QWidget *>(QString(), Qt::FindDirectChildrenOnly);
        if (children.size() + static_cast<int>(stack.size()) + nodes.size() > 256)
            throw std::invalid_argument("widget tree exceeds budget");
        for (auto it = children.crbegin(); it != children.crend(); ++it)
            stack.push_back({*it, id, item.depth + 1});
    }
    return QJsonDocument(nodes).toJson(QJsonDocument::Compact);
}

QByteArray ozmaQtIntent(QWidget *root, const QByteArray &appId) {
    if (appId.contains('\0')) throw std::invalid_argument("invalid application id");
    std::unique_ptr<char, decltype(&ozma_widget_free)> result(
        ozma_widget_compile(appId.constData(),ozmaQtCapture(root).constData()), ozma_widget_free);
    if (!result) throw std::invalid_argument("invalid widget inventory");
    return QByteArray(result.get());
}
#ifdef OZMA_FIXTURE
#include <QApplication>
#include <QCheckBox>
#include <QLineEdit>
#include <QPushButton>
#include <iostream>

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    QWidget root;
    root.setObjectName(QStringLiteral("root"));
    auto *title = new QLabel(QStringLiteral("Title"), &root);
    title->setObjectName(QStringLiteral("title"));
    auto *name = new QLineEdit(&root);
    name->setObjectName(QStringLiteral("name"));
    name->setPlaceholderText(QStringLiteral("Name"));
    auto *ok = new QCheckBox(QStringLiteral("OK"), &root);
    ok->setObjectName(QStringLiteral("ok"));
    auto *save = new QPushButton(QStringLiteral("Save"), &root);
    save->setObjectName(QStringLiteral("save"));
    root.show();
    std::cout << ozmaQtIntent(&root,"editor").constData() << std::endl;
    return 0;
}
#endif
