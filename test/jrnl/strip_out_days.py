from common.parsers.journal.daydata import parse_jrnl_data, DayData 
from datetime import datetime as dt


if __name__ == '__main__':
    with open(f'{ALL_FILE}', 'r') as f:
        day_list = parse_jrnl_data(f)
        day_map = {day.get_date_str(): day for day in day_list}
    with open('local/SELECTED_DATES.txt', 'r') as f:
        target_dates_list = [line.strip() for line in f]
        formatted_target_dates = [dt.strptime(d, '%m/%d/%Y').strftime('%Y-%m-%d') for d in target_dates_list]
        with open('local/SELECTED_DAYS_DATA.txt', 'w') as out_f:
            for d in formatted_target_dates:
                if d not in day_map:
                    print(f"Day {d} not found in journal.")
                    raise ValueError(f"Day {d} not found in journal.")
                else:
                    day = day_map[d]
                    out_f.write(f"{day.slash_day_date_str}\n")
                    out_f.write("".join(day.raw_items))
                    out_f.write("\n")
