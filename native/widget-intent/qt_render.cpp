#include "qt_render.h"
#include "ozma_widget.h"

#include <QAbstractButton>
#include <QComboBox>
#include <QDialog>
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
#include <QTreeWidget>
#include <QVBoxLayout>
#include <QWidget>

#include <memory>
#include <stdexcept>
#include <unordered_map>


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
        if (dispatch) QObject::connect(v, &QPushButton::clicked, v, [v, id, dispatch] {
            if (v->isEnabled() && v->isVisible()) dispatch(id, QStringLiteral("activate"), QString());
        });
        w = v;
    } else if (role == QLatin1String("toggle")) {
        auto *v = new QPushButton(label, parent);
        v->setCheckable(true);
        if (dispatch) QObject::connect(v, &QPushButton::toggled, v, [v, id, dispatch](bool on) {
            if (v->isEnabled() && v->isVisible()) dispatch(id, QStringLiteral("toggle"), on ? QStringLiteral("true") : QStringLiteral("false"));
        });
        w = v;
    } else if (role == QLatin1String("text-input")) {
        auto *v = new QLineEdit(parent);
        v->setPlaceholderText(label);
        if (dispatch) QObject::connect(v, &QLineEdit::returnPressed, v, [v, id, dispatch] {
            if (v->isEnabled() && v->isVisible() && v->echoMode()==QLineEdit::Normal) dispatch(id, QStringLiteral("submit"), v->text());
        });
        w = v;
    } else if (role == QLatin1String("range")) w = new QSlider(Qt::Horizontal, parent);
    else if (role == QLatin1String("choice")) w = new QComboBox(parent);
    else if (role == QLatin1String("progress")) w = new QProgressBar(parent);
    else if (role == QLatin1String("list")) w = new QListWidget(parent);
    else if (role == QLatin1String("text-area")) w = new QPlainTextEdit(parent);
    else if (role == QLatin1String("tree")) w = new QTreeWidget(parent);
    else if (role == QLatin1String("table")) w = new QTableWidget(parent);
    else if (role == QLatin1String("menu")) {
        w = new QMenu(label,parent);
    } else {
        throw std::invalid_argument("unsupported widget role");
    }
    w->setObjectName(id);
    w->setEnabled(node.value(QStringLiteral("enabled")).toBool(true));
    if (parent) w->setVisible(node.value(QStringLiteral("visible")).toBool(true));
    return w;
}
}

QWidget *ozmaQtRender(const QByteArray &records, OzmaQtDispatch dispatch) {
    if(records.contains('\0')) throw std::invalid_argument("embedded null");
    JsonPtr validated(ozma_widget_validate(records.constData()), ozma_widget_free);
    if (!validated) throw std::invalid_argument("invalid widget inventory");
    const QJsonDocument doc = QJsonDocument::fromJson(QByteArray(validated.get()));
    if (!doc.isArray()) throw std::invalid_argument("invalid validated inventory");

    std::unique_ptr<QWidget> root;
    std::unordered_map<std::string, QWidget *> widgets;
    const QJsonArray nodes = doc.array();
    for (const QJsonValue &value : nodes) {
        if (!value.isObject()) throw std::invalid_argument("invalid widget node");
        const QJsonObject node = value.toObject();
        const QString id = stringField(node, "id");
        QWidget *parent = nullptr;
        const QJsonValue parentValue = node.value(QStringLiteral("parent"));
        if (!parentValue.isNull()) {
            const auto it = widgets.find(parentValue.toString().toUtf8().toStdString());
            if (it == widgets.end()) throw std::invalid_argument("invalid widget parent");
            parent = it->second;
        }
        QWidget *w = makeWidget(node, parent, dispatch);
        if (!root) root.reset(w);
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
    if (!root) throw std::invalid_argument("empty widget inventory");
    root->setVisible(nodes.first().toObject()["visible"].toBool());
    return root.release();
}
#ifdef OZMA_FIXTURE
#include "qt_capture.h"
#include <QApplication>
#include <iostream>
int main(int argc,char **argv){
    QApplication app(argc,argv);
    std::string raw;std::getline(std::cin,raw,'\0');int events=0;
    std::unique_ptr<QWidget> root(ozmaQtRender(QByteArray::fromStdString(raw),[&](const QString &id,const QString &event,const QString &){events+=id=="save" && event=="activate"?1:100;}));
    auto *button=root->findChild<QPushButton *>("save");if(!button||events)return 1;
    button->click();if(events!=1)return 1;
    std::cout<<ozmaQtIntent(root.get(),"editor").constData()<<std::endl;
}
#endif
