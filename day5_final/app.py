from __future__ import annotations

import html
from pathlib import Path

import gradio as gr
from dotenv import load_dotenv

from traces import DB_PATH, history_for_trader, list_traders, recent_traces, recent_trades

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(override=True)
load_dotenv(BASE_DIR / ".env.sample", override=False)


def fmt_holdings(holdings: dict) -> str:
    if not holdings:
        return "—"
    return ", ".join(f"{k}: {v}" for k, v in holdings.items())


def trader_last_value(trader_name: str) -> float:
    history = history_for_trader(trader_name, limit=1, db_path=DB_PATH)
    if not history:
        return 0.0
    return float(history[0]["portfolio_value"])


def kpi_html(traders: list[dict], trades: list[dict], traces: list[dict]) -> str:
    trader_count = len(traders)
    total_cash = sum(float(t["cash"]) for t in traders)
    total_portfolio = sum(trader_last_value(t["name"]) for t in traders)
    total_positions = sum(sum(int(v) for v in t["holdings"].values()) for t in traders)
    total_trades = len(trades)
    total_traces = len(traces)

    def card(title: str, value: str) -> str:
        return f"""
        <div style="background:#ffffff;border:1px solid #d9dee8;border-radius:14px;padding:14px;">
          <div style="font-size:13px;color:#667085;margin-bottom:6px;">{html.escape(title)}</div>
          <div style="font-size:28px;font-weight:700;color:#101828;">{html.escape(value)}</div>
        </div>
        """

    return f"""
    <div style="display:grid;grid-template-columns:repeat(3,minmax(180px,1fr));gap:12px;margin:12px 0 18px 0;">
      {card("Traders actifs", str(trader_count))}
      {card("Cash total", f"{total_cash:,.2f}")}
      {card("Valeur portefeuille totale", f"{total_portfolio:,.2f}")}
      {card("Positions totales", str(total_positions))}
      {card("Trades récents (fenêtre UI)", str(total_trades))}
      {card("Traces récentes (fenêtre UI)", str(total_traces))}
    </div>
    """


def trader_card(trader: dict) -> str:
    history = history_for_trader(trader["name"], limit=6, db_path=DB_PATH)
    latest_values = " → ".join(
        str(round(float(item["portfolio_value"]), 2)) for item in reversed(history)
    ) if history else "n/a"

    current_value = trader_last_value(trader["name"])

    return f"""
    <div style="border:1px solid #d9dee8;border-radius:14px;padding:14px;background:#ffffff;box-shadow:0 1px 3px rgba(16,24,40,.05);">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <h3 style="margin:0;color:#101828;">{html.escape(trader['name'])}</h3>
        <span style="font-size:12px;color:#475467;background:#f2f4f7;padding:4px 8px;border-radius:999px;">
          {html.escape(trader['model_label'])}
        </span>
      </div>

      <div style="font-size:14px;line-height:1.55;color:#101828;">
        <div><b>Espèces :</b> {float(trader['cash']):,.2f}</div>
        <div><b>Avoirs :</b> {html.escape(fmt_holdings(trader['holdings']))}</div>
        <div><b>Valeur portefeuille :</b> {current_value:,.2f}</div>
        <div><b>Dernière décision :</b> {html.escape(trader['last_decision'])}</div>
        <div style="margin-top:10px;"><b>Stratégie :</b> {html.escape(trader['strategy'])}</div>
        <div style="margin-top:10px;"><b>Historique portefeuille :</b> {html.escape(latest_values)}</div>
      </div>
    </div>
    """


def trades_table(trades: list[dict]) -> str:
    if not trades:
        return "<p>Aucun trade récent.</p>"

    rows = "".join(
        f"""
        <tr>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['created_at'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['trader_name'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['side'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['symbol'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{t['qty']}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{float(t['price']):.2f}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['note'])}</td>
        </tr>
        """
        for t in trades
    )

    return f"""
    <table style="width:100%;border-collapse:collapse;font-size:14px;">
      <thead>
        <tr style="background:#f9fafb;text-align:left;">
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Date</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Trader</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Side</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Symbole</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Qté</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Prix</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Note</th>
        </tr>
      </thead>
      <tbody>
        {rows}
      </tbody>
    </table>
    """


def traces_table(traces: list[dict]) -> str:
    if not traces:
        return "<p>Aucune trace récente.</p>"

    rows = "".join(
        f"""
        <tr>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['created_at'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['trader_name'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['event_type'])}</td>
          <td style="padding:8px;border-bottom:1px solid #eaecf0;">{html.escape(t['message'])}</td>
        </tr>
        """
        for t in traces
    )

    return f"""
    <table style="width:100%;border-collapse:collapse;font-size:14px;">
      <thead>
        <tr style="background:#f9fafb;text-align:left;">
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Date</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Trader</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Type</th>
          <th style="padding:8px;border-bottom:1px solid #d0d5dd;">Message</th>
        </tr>
      </thead>
      <tbody>
        {rows}
      </tbody>
    </table>
    """


def render_dashboard() -> str:
    traders = list_traders(DB_PATH)
    trades = recent_trades(20, DB_PATH)
    traces = recent_traces(30, DB_PATH)

    trader_cards = "".join(trader_card(t) for t in traders)

    return f"""
    <div style="font-family:Arial,sans-serif;background:#f5f7fb;padding:18px;color:#101828;">
      <h1 style="margin-top:0;">Jour 5 Final — Trading Floor MVP</h1>
      <p style="margin-top:0;color:#475467;">
        SQLite : <code>{html.escape(str(DB_PATH))}</code>
      </p>

      {kpi_html(traders, trades, traces)}

      <div style="display:grid;grid-template-columns:repeat(2,minmax(320px,1fr));gap:14px;">
        {trader_cards}
      </div>

      <div style="display:grid;grid-template-columns:1fr;gap:14px;margin-top:18px;">
        <div style="border:1px solid #d9dee8;border-radius:14px;padding:14px;background:#ffffff;">
          <h3 style="margin-top:0;">Trades récents</h3>
          {trades_table(trades)}
        </div>

        <div style="border:1px solid #d9dee8;border-radius:14px;padding:14px;background:#ffffff;">
          <h3 style="margin-top:0;">Traces récentes</h3>
          {traces_table(traces)}
        </div>
      </div>
    </div>
    """


with gr.Blocks(title="Jour 5 Final — Trading Floor MVP") as demo:
    gr.Markdown(
        """
# Jour 5 Final — MVP de la salle des échanges

1. Lancez `reset_traders.py`
2. Lancez dans un terminal `trading_floor.py`
3. Lancez dans un autre terminal `app.py`
4. Cliquez sur **Rafraîchir**
        """
    )
    dashboard = gr.HTML()
    refresh = gr.Button("Rafraîchir")
    demo.load(render_dashboard, inputs=None, outputs=dashboard)
    refresh.click(render_dashboard, inputs=None, outputs=dashboard)

if __name__ == "__main__":
    demo.launch()
