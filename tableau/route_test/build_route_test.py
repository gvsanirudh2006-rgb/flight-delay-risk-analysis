"""Route test: one chart, one filter, one dashboard, generated in code.

Proves that a workbook written as XML, with a packaged .hyper extract, opens
in Tableau Public desktop. Nothing here is published.

Run: python -m tableau.route_test.build_route_test
"""
import zipfile
from pathlib import Path

from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter, SqlType,
                             TableDefinition, TableName, Telemetry)

from src import clean, config, load

HERE = Path(__file__).resolve().parent
HYPER = HERE / "route_test.hyper"
TWBX = HERE / "route_test.twbx"
DS = "federated.routetest01"


def build_extract() -> None:
    """Airline x month counts, written to a .hyper file (table Extract.Extract)."""
    con = load.connect()
    clean.register_clean(con)
    rows = con.execute("""
        SELECT a.AIRLINE AS airline_name, f.MONTH::INT AS month,
               count(*)::BIGINT AS scheduled,
               count(*) FILTER (WHERE MEASURED)::BIGINT AS measured,
               count(*) FILTER (WHERE IS_DELAYED)::BIGINT AS delayed
        FROM flights f JOIN airlines a ON f.AIRLINE = a.IATA_CODE
        GROUP BY ALL ORDER BY 1, 2""").fetchall()
    table = TableDefinition(TableName("Extract", "Extract"), [
        TableDefinition.Column("airline_name", SqlType.text()),
        TableDefinition.Column("month", SqlType.int()),
        TableDefinition.Column("scheduled", SqlType.big_int()),
        TableDefinition.Column("measured", SqlType.big_int()),
        TableDefinition.Column("delayed", SqlType.big_int()),
    ])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hyper:
        with Connection(hyper.endpoint, HYPER, CreateMode.CREATE_AND_REPLACE) as hc:
            hc.catalog.create_schema("Extract")
            hc.catalog.create_table(table)
            with Inserter(hc, table) as ins:
                ins.add_rows(rows)
                ins.execute()
    print(f"[route test] extract: {len(rows)} rows")


TWB = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook source-build='2026.3.0 (20263.26.1120.1648)' source-platform='win' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <datasources>
    <datasource caption='Route test' inline='true' name='{DS}' version='18.1'>
      <connection class='federated'>
        <named-connections>
          <named-connection caption='route_test' name='hyper.routetest01'>
            <connection authentication='auth-none' author-locale='en_US' class='hyper' dbname='Data/route_test.hyper' default-settings='yes' schema='Extract' sslmode='' tablename='Extract' username='tableau' />
          </named-connection>
        </named-connections>
        <relation connection='hyper.routetest01' name='Extract' table='[Extract].[Extract]' type='table' />
      </connection>
      <aliases enabled='yes' />
      <column caption='Airline' datatype='string' name='[airline_name]' role='dimension' type='nominal' />
      <column caption='Month' datatype='integer' name='[month]' role='dimension' type='ordinal' />
      <column caption='Scheduled Flights' datatype='integer' name='[scheduled]' role='measure' type='quantitative' />
      <column caption='Measured Flights' datatype='integer' name='[measured]' role='measure' type='quantitative' />
      <column caption='Delayed Flights' datatype='integer' name='[delayed]' role='measure' type='quantitative' />
      <column caption='Delay Rate' datatype='real' default-format='p0.0%' name='[Calc_DelayRate]' role='measure' type='quantitative'>
        <calculation class='tableau' formula='SUM([delayed]) / SUM([measured])' />
      </column>
    </datasource>
  </datasources>
  <worksheets>
    <worksheet name='Delay Rate by Airline'>
      <layout-options>
        <title>
          <formatted-text>
            <run bold='true' fontsize='14'>Delay Rate by airline (route test)</run>
            <run>Æ&#10;</run>
            <run fontsize='10'>Share of completed, non-diverted flights arriving 15+ min late</run>
          </formatted-text>
        </title>
      </layout-options>
      <table>
        <view>
          <datasources>
            <datasource caption='Route test' name='{DS}' />
          </datasources>
          <datasource-dependencies datasource='{DS}'>
            <column caption='Airline' datatype='string' name='[airline_name]' role='dimension' type='nominal' />
            <column caption='Month' datatype='integer' name='[month]' role='dimension' type='ordinal' />
            <column caption='Measured Flights' datatype='integer' name='[measured]' role='measure' type='quantitative' />
            <column caption='Delayed Flights' datatype='integer' name='[delayed]' role='measure' type='quantitative' />
            <column caption='Delay Rate' datatype='real' default-format='p0.0%' name='[Calc_DelayRate]' role='measure' type='quantitative'>
              <calculation class='tableau' formula='SUM([delayed]) / SUM([measured])' />
            </column>
            <column-instance column='[airline_name]' derivation='None' name='[none:airline_name:nk]' pivot='key' type='nominal' />
            <column-instance column='[month]' derivation='None' name='[none:month:ok]' pivot='key' type='ordinal' />
            <column-instance column='[Calc_DelayRate]' derivation='User' name='[usr:Calc_DelayRate:qk]' pivot='key' type='quantitative' />
          </datasource-dependencies>
          <filter class='categorical' column='[{DS}].[none:month:ok]'>
            <groupfilter function='level-members' level='[none:month:ok]' user:ui-enumeration='all' user:ui-marker='enumerate' />
          </filter>
          <sort class='computed' column='[{DS}].[none:airline_name:nk]' direction='DESC' using='[{DS}].[usr:Calc_DelayRate:qk]' />
          <slices>
            <column>[{DS}].[none:month:ok]</column>
          </slices>
          <aggregation value='true' />
        </view>
        <style />
        <panes>
          <pane selection-relaxation-option='selection-relaxation-allow'>
            <view>
              <breakdown value='auto' />
            </view>
            <mark class='Bar' />
            <encodings>
              <text column='[{DS}].[usr:Calc_DelayRate:qk]' />
            </encodings>
            <style>
              <style-rule element='mark'>
                <format attr='mark-labels-show' value='true' />
                <format attr='mark-color' value='#D55E00' />
              </style-rule>
            </style>
          </pane>
        </panes>
        <rows>[{DS}].[none:airline_name:nk]</rows>
        <cols>[{DS}].[usr:Calc_DelayRate:qk]</cols>
      </table>
    </worksheet>
  </worksheets>
  <dashboards>
    <dashboard name='Route Test Dashboard'>
      <style />
      <size maxheight='800' maxwidth='1200' minheight='800' minwidth='1200' />
      <zones>
        <zone h='100000' id='1' type='layout-basic' w='100000' x='0' y='0'>
          <zone h='100000' id='2' name='Delay Rate by Airline' w='80000' x='0' y='0' />
          <zone h='100000' id='3' mode='checkdropdown' name='Delay Rate by Airline' param='[{DS}].[none:month:ok]' type='filter' w='20000' x='80000' y='0' />
        </zone>
      </zones>
    </dashboard>
  </dashboards>
  <windows>
    <window class='worksheet' name='Delay Rate by Airline'>
      <cards>
        <edge name='left'>
          <strip size='160'>
            <card type='pages' />
            <card type='filters' />
            <card type='marks' />
          </strip>
        </edge>
        <edge name='top'>
          <strip size='2147483647'><card type='columns' /></strip>
          <strip size='2147483647'><card type='rows' /></strip>
          <strip size='31'><card type='title' /></strip>
        </edge>
        <edge name='right'>
          <strip size='160'>
            <card param='[{DS}].[none:month:ok]' type='filter' />
          </strip>
        </edge>
      </cards>
    </window>
    <window class='dashboard' maximized='true' name='Route Test Dashboard'>
      <viewpoints>
        <viewpoint name='Delay Rate by Airline' />
      </viewpoints>
      <active id='-1' />
    </window>
  </windows>
</workbook>
"""


def build_twbx() -> None:
    """Package the workbook XML and the extract into a .twbx (a zip file)."""
    with zipfile.ZipFile(TWBX, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("route_test.twb", TWB)
        zf.write(HYPER, "Data/route_test.hyper")
    print(f"[route test] wrote {TWBX.name}")


if __name__ == "__main__":
    build_extract()
    build_twbx()
